# Limit order books in brief

<!-- github-only -->
> On GitHub the sections taken from the [README](../../README.md) appear empty; the documentation site fills them in.
<!-- /github-only -->

You do not need to know much about markets to use lobpack, but the format makes more sense once you know what it stores.

## What a limit order book is

<!-- include: ../../README.md#a-short-introduction-to-limit-order-books -->

## Price levels and individual orders, side by side

The same moment in a market, as each kind of feed would describe it:

=== "Price levels (L2)"

    | side | price | size |
    |---|---|---|
    | bid | 100.25 | 1.5 |
    | bid | 100.20 | 3.0 |
    | ask | 100.30 | 2.0 |

    An update then says, for example, "bid 100.25 is now 0", and the level is gone. Who placed the orders behind a level is not
    visible.

=== "Individual orders (L3)"

    | order id | side | price | quantity |
    |---|---|---|---|
    | 233813 | bid | 100.25 | 1.0 |
    | 233815 | bid | 100.25 | 0.5 |
    | 233802 | bid | 100.20 | 3.0 |
    | 233820 | ask | 100.30 | 2.0 |

    An update says, for example, "order 233813 was executed" or "order 233815 was cancelled". Adding up the orders at each
    price gives the price-level view.

In lobpack, price levels are the [`levels` table layout](../user-guide/layouts.md#levels-price-level-updates) and raw recordings
of Coinbase, Bybit and similar feeds. Individual orders are the experimental [`itch` layout](../user-guide/per-order.md) and raw
Kraken level3 recordings.

## What makes order books compressible

<!-- include: ../../README.md#what-makes-order-books-compressible -->

The [format specification](../SPEC.md) gives the details, and the [design decisions](../decisions/README.md) say why it is built
the way it is.
