# The per-order layout (experimental)

!!! warning "Experimental"
    The `itch` layout works and is tested on every release, but its file layout may still change and it is not covered by the
    compatibility promise yet. Keep the source data for anything you store this way. It becomes stable once its layout is
    written into the specification, checked by a second implementation or an independent review, and fuzzed in CI for a release
    (see [Contributing](../contributing.md#stable-and-experimental)).

The `itch` layout stores individual order events, one row per event, in the shape of Nasdaq TotalView-ITCH. On a full day of
ITCH for QQQ it takes about 31 bits an event, half of what Parquet needs (see [benchmarks](../benchmark-results.md)).

## Columns

| Column | Type | Meaning |
|---|---|---|
| `ts` | uint64 | event time in nanoseconds (ITCH: since midnight) |
| `ref` | uint64 | the order's reference number |
| `new_ref` | uint64 | the new reference of a replaced order (`U`); for executions (`E`, `C`) the match number; else 0 |
| `shares` | uint32 | shares added, executed or cancelled |
| `price` | uint32 | price in the feed's units (ITCH: dollars times 10,000); for `C` the execution price |
| `type` | uint8 | the ITCH message type as an ASCII code: `A`, `F` (add), `E`, `C` (executed), `X` (cancel), `D` (delete), `U` (replace) |
| `side` | uint8 | `B` or `S` as an ASCII code for adds; for `C` the printable flag (`Y` or `N`); 0 otherwise |

```python
import numpy as np
import pandas as pd
import lobpack

events = pd.DataFrame({
    "ts":      np.array([34_200_000_000_000, 34_200_000_500_000, 34_200_001_000_000], np.uint64),
    "ref":     np.array([5, 5, 7], np.uint64),
    "new_ref": np.zeros(3, np.uint64),
    "shares":  np.array([100, 40, 200], np.uint32),
    "price":   np.array([1_000_000, 0, 1_000_100], np.uint32),
    "type":    np.frombuffer(b"AEA", np.uint8),
    "side":    np.frombuffer(b"B\x00S", np.uint8),
})
lobpack.write(events, "events.lobpack")
assert lobpack.read_pandas("events.lobpack").equals(events)
```

## How it is stored

The writer replays the order book as it goes, and stores only what the book does not already say. An event that acts on an
existing order names it by its rank among the live orders, counted from the newest, instead of by its 64-bit reference
([decision 0004](../decisions/0004-recency-rank-references.md)): most cancels and executions hit an order placed moments
earlier, so the rank usually takes a few bits. A price or quantity the book already knows costs a flag. Timestamps are stored as
gaps from the previous event, and on ITCH they are most of what is left (about 20 bits an event, close to what any model we
tried could do; see [the open problems](../proofs.md)).

Reading replays the book again, which makes this layout slower to read than the price-level one. Files with at least 500,000
events carry a checkpoint of the book halfway through, so a reader with two threads replays both halves at once.

## Your own per-order data

The layout is built around ITCH's message types, and a table holding any other `type` raises `ValueError` (it is not
stored in the `columns` layout instead, as a `levels` table that breaks a rule is). Any per-order feed that can be expressed as adds, executions, cancels,
deletes and replaces fits. For raw per-order recordings that should come back byte for byte, such as Kraken level3, use
[`lobpack pack`](recordings.md) instead: it uses a separate per-order codec designed around the feed's own lines.

The code is in `lobpack/experimental/`, and `lobpack/experimental/ordc_spec.py` is an executable specification of the codec in
plain Python.
