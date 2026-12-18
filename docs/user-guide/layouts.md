# Table layouts

`lobpack.write` stores every table in one of four layouts. With the default `layout="auto"` it picks one of three from the column
names; the fourth, `snapshots`, is used only when you ask for it:

| Layout | Chosen when the table has | Stored with | Status |
|---|---|---|---|
| `levels` | `ts_recv`, `ts_exch`, `msg`, `side`, `price`, `size` | the price-level codec | stable |
| `snapshots` | never chosen by `auto`: pass `layout="snapshots"` for a table of whole snapshots with the `levels` columns | the price-level codec, each block as the snapshots or the changes between them | stable from 0.29.0 |
| `itch` | `ts`, `ref`, `new_ref`, `shares`, `price`, `type`, `side` | the book-aware per-order codec | experimental |
| `columns` | anything else | each column by itself | stable |

You can also name the layout: `lobpack.write(df, path, layout="levels")`. In every layout, columns beyond the required ones are
kept and come back exactly, and every value comes back with its dtype. "Stable" means that every file written in that layout by
version 0.23.0 or later will be read by every later version; the [compatibility promise](../USAGE.md#which-files-read-with-which-version)
gives the details.

## `levels`: price-level updates

One row per price-level update, as a feed such as Coinbase `level2` or Bybit `orderbook` sends them.

| Column | Type | Meaning |
|---|---|---|
| `ts_recv` | integer, ns | when the message was received |
| `ts_exch` | integer, ns | the exchange's timestamp for the message |
| `msg` | integer | the message the row belongs to; rows of one message share it |
| `side` | integer | `1` for a bid, `-1` for an ask |
| `price` | integer or float | the level's price |
| `size` | integer or float | the level's new total size; `0` removes it |

The rules a table must follow:

- `msg` never decreases, and the rows of one message are next to each other. Message numbers need not be consecutive (gaps are
  stored), but consecutive numbers cost nothing.
- The rows of one message share `ts_recv` and `ts_exch`.
- `ts_recv` never decreases from one message to the next and lies in `[0, 2**62)`.
- `side` is `1` or `-1`.
- Prices are positive and sizes are not negative. Both are integers, or floats that are exact decimals: values such as
  `60397.91` that become whole numbers when multiplied by a power of ten (up to 10^12) and give the same float back.
- A message lists each side and price at most once.
- After dividing by the largest whole number that divides them all, prices stay below 2^30 and sizes below 2^56.

Inside a message the rows may come in any order. lobpack stores them bids best first, then asks best first, and if your table
listed them differently it also stores your order, so the rows come back exactly as you gave them. Tables that are already in
book order are a little smaller and faster to write.

A table that has these columns but breaks a rule is not refused: it is stored in the `columns` layout, and the file's description
records why (`lobpack.frames.meta(path)["note"]`). Passing `layout="levels"` explicitly does the same.

!!! tip "Timestamps in other units"
    `ts_recv` and `ts_exch` are nanoseconds. If your data has microseconds or milliseconds, multiply it into nanoseconds before
    writing; the values come back as you wrote them.

## `snapshots`: sampled books

If you sample the book every second or every few seconds, every message is a whole snapshot: every level of the top D, or of the
whole book. Such a table has the `levels` columns, but most deep levels repeat from one snapshot to the next.
`lobpack.write(df, path, layout="snapshots")` stores each ten-minute block either as the snapshots or as the changes between
them (the first snapshot whole, then the levels whose size changed, and size 0 for a level that left), whichever is smaller, and
`lobpack.read` gives the snapshots back exactly. On Coinbase ETH-USD at full depth sampled every second the file is about three
times smaller than the `levels` layout; where whole snapshots are smaller (the top 10 levels) it is the `levels` file plus a few
bytes. Each snapshot must list its bids best first, then its asks best first, each price once; a table that does not is stored
as `levels`, with the reason in the description. Versions before 0.29.0 refuse these files with an error.
[Decision 0006](../decisions/0006-snapshot-layout.md) explains why this is a layout of its own.

## `itch`: individual orders (experimental)

One row per order event, in the columns that Nasdaq TotalView-ITCH uses. The [per-order layout](per-order.md) page describes
it, and its layout may still change.

## `columns`: any table of numbers

Any table whose columns are integers, booleans or floats. Each column is stored by itself, as the smaller of its values and its
differences, with a whole-number coder; floats that are exact decimals are stored as integers and others by their 64-bit
patterns, so `NaN` and infinities come back. One known limitation: in a float column whose values are all exact decimals,
`-0.0` comes back as `0.0` (the two compare equal, so the read-back check does not catch it). If the sign of zero matters to
you, store it as well, for example `np.signbit(x)` in a boolean column. This layout knows nothing about order books, so expect sizes roughly in line with other column formats.

Text columns are not supported yet in any layout. Map them to numbers (for example a symbol to an integer code) before writing.

## Looking inside a file

```python
lobpack.schema("book.lobpack")
# {'ts_recv': 'int64', 'ts_exch': 'int64', 'msg': 'int64', 'side': 'int64', 'price': 'float64', ...}

lobpack.frames.meta("book.lobpack")["layout"]
# 'levels'
```

`schema` decodes no data: it reads the file's description, the columns and their dtypes. It does read the whole file into
memory and check its sections, so on a large file it takes about as long as reading the file from disk. The byte layout of each part is in
the [specification](../SPEC.md#10e-dataframe-files-lobpackwrite-schema-frame1).
