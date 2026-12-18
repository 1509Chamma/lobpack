# 0004. Order events name their order by recency rank, not by id

**Status:** Accepted (December 2026)

## Context
In a market-by-order feed such as Nasdaq ITCH, every cancel, execution and replacement names the order it acts on by a 64-bit
reference number. The orders acted on are nearly always recent. Counting each stock's live orders from the newest, on the
Nasdaq ITCH day of 30 January 2019 these events name one of the 64 newest in 96.0% of cases and one of the 128 newest in 98.7%
(median rank 6), across all 8,695 stocks; on QQQ the figures are 92.3% and 97.0% (`bench/results/r84b_market_scale.txt`).

## Decision
The per-order layout replays the book while writing and reading, and stores each reference as the order's rank among the live
orders, counted from the newest, instead of its id.

## Consequences
References cost a few bits instead of 64, which is most of the layout's advantage over general formats. Reading requires the
replay, so decoding a file is sequential unless the writer stores checkpoints of the live book; the per-order layout stays
experimental while checkpoints and random access are studied.
