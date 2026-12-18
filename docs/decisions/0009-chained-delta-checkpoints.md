# 0009. Replay checkpoints are stored as a chain of deltas

**Status:** Accepted (December 2026). Supersedes the part of [0008](0008-paged-per-order-streams.md) about how checkpoints are
stored; the paged streams, the seek table, the checkpoint spacing and the range reads of 0008 stand.

## Context
Decision 0008 stored every replay checkpoint of a per-order index in full: all live orders, about 34 bits each. On deep books
that is most of the index's cost: +10.4% of the file on QQQ (about 6,600 live orders) and +20.2% on AAPL (about 40,000), while
the paged streams and seek table cost under 0.03 bits an event (`bench/results/r90_orders_seek.txt`). Between two checkpoints
most live orders survive unchanged: a checkpoint coded against the one before costs 2.4-7% of a full one on QQQ and 1-7.6% on
AAPL, but 38-74% on thin books (`bench/results/r87_random_access.txt`). The Lean proof `proofs/LobBound/DeltaCheckpoints.lean`
(on `main`) shows that a survivor bitmap plus the new orders is no larger than a full checkpoint of b bits an order exactly when
|L1| <= b |L1 ∩ L2|, that is when more than one order in b survives from one checkpoint to the next. 0008 kept the index opt-in until this was done, and reserved a version byte in section ORSK for it.

## Decision
`write(..., index=True)` writes ORSK version 2. Each checkpoint is either full, as before, or a delta against the checkpoint
just before it: which base orders went (a bitmap or a list of gaps, whichever is smaller), which survivors' shares changed and by
how much, and the orders added since, coded as a full checkpoint codes its orders. A per-checkpoint kind in the checkpoint table
says which. The first checkpoint is full and the writer stores a full one every 32 checkpoints, so rebuilding a checkpoint
decodes one full body and at most 31 deltas. The writer stores a full checkpoint whenever a state is not of the delta's form or
its delta does not decode back exactly (neither happens on the replay's own states). The write's read-back check rebuilds every
checkpoint from the written bytes and replays every segment against it, so every delta is checked. Version 1 sections (full
checkpoints only) still read. Layout version 3 of ORDC does not change.

The period of 32 was measured against 8 and 16 (`bench/results/r93_orders_delta.txt`). Only QQQ, with 52 checkpoints, can tell
them apart: a full checkpoint every 16 costs +0.4% of the file more than every 32 and saves about 0.5 ms (6%) of a range read;
every 8 costs +1.0% more and is slightly faster than full checkpoints. The other stocks have at most 12 checkpoints, so only
their first is full under 16 or 32. We keep 32, the research rule, because size is what decides whether the index can be on by
default, and record the alternative.

## Consequences
The index costs 0.4-0.7% of the file on all four measured stocks: QQQ +0.74% (was +10.36%), AAPL +0.45% (was +20.21%), AA +0.62%
(was +1.05%), A +0.44% (was +0.45%). Writes take as long as with full checkpoints. A range read rebuilds its checkpoint from a
chain, which adds 0.05-0.9 ms (QQQ +0.4-0.5 ms on 7-9 ms, AAPL +0.7-0.8 ms on 7 ms); range reads stay 9-16 times faster than a
whole read on QQQ and AAPL. A damaged delta spoils every checkpoint after it up to the next full one; section checksums guard the
bytes as before, and a range read still trusts the checkpoint it starts from. Whether the index should now be on by default for
large files is left open: it is under 1% of the file, but writes are 13-54% slower and two-thread whole reads of index files
are up to a quarter slower than of plain files.
