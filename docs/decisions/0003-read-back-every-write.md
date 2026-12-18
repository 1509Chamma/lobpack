# 0003. Every write is read back and compared before it is kept

**Status:** Accepted (December 2026)

## Context
People will store market data they cannot record again. A codec bug that silently changes a value would be worse than any
loss of speed or size.

## Decision
`lobpack.write` decodes the file it has just made, through the same code that `read` uses, and compares every column with the
input. If anything differs it raises an error and writes nothing. Price-level files are checked one block at a time, so the
check never holds a whole decoded table.

## Consequences
Writes cost a few per cent more time. A bug in the codec shows up as a failed write rather than as wrong data found months
later. The check covers the DataFrame layer as well as the codec, because it goes through `read`.
