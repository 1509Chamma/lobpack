# 0004. Order events name their order by recency rank, not by id

**Status:** Accepted (December 2026)

## Context
In a market-by-order feed such as Nasdaq ITCH, every cancel, execution and replacement names the order it acts on by a 64-bit
reference number. The orders acted on are nearly always recent: on QQQ about 60% of these events name one of the last 64 live
orders added and about 80% one of the last 128.

## Decision
The per-order layout replays the book while writing and reading, and stores each reference as the order's rank among the live
orders, counted from the newest, instead of its id.

## Consequences
References cost a few bits instead of 64, which is most of the layout's advantage over general formats. Reading requires the
replay, so decoding a file is sequential unless the writer stores checkpoints of the live book; the per-order layout stays
experimental while checkpoints and random access are studied.
