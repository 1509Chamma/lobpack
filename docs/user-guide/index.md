# User guide

lobpack does two jobs, and the guide is organised around them.

**Storing tables.** You have order book data in pandas or Polars, perhaps already cleaned and normalised, and want it smaller
on disk without losing anything. `lobpack.write` and `lobpack.read_pandas` / `read_polars` are all you need; the
[table layouts](layouts.md) say which columns make the order-book codec apply, and
[reading parts of a file](partial-reads.md) shows how to decode only what a query uses.

**Archiving raw feeds.** You record an exchange's websocket feed as JSON lines and want to keep the recordings exactly, byte
for byte, in less space than zstd gives. `lobpack pack` and `lobpack unpack` do that for Coinbase, Bybit and Kraken today, and a
new venue is a short Python class. See [recording raw feeds](recordings.md).

The other pages cover the [options](options.md) and the [experimental per-order layout](per-order.md), and the
[usage notes](../USAGE.md) keep the detailed measurements behind each choice.
