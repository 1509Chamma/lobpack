# 0008. Per-order files can carry a seek table and replay checkpoints for random access

**Status:** Accepted (December 2026)

## Context
Decision 0004 stores each order reference as a rank among the live orders, so decoding a per-order file is a replay of the book
from its first event. Reading one minute of QQQ meant decoding and replaying all 3.4 million events. Measurements on the Nasdaq
ITCH day of 30 January 2019 (`bench/results/r80_checkpoint_spacing.txt`, `bench/results/r87_random_access.txt`) showed that
cutting each stream into pages costs nothing inside a fixed grid of Pcodec chunks, that a replay checkpoint costs about 34 bits
per live order, and that the best checkpoint spacing grows with the depth of the book.

## Decision
`write(..., index=True)` writes layout version 3 of the per-order section: every stream coded as Pcodec chunks of 2^18 events,
cut into pages of 2^14 events, with a seek table of each page's first time, value counts and byte lengths; and a new section,
ORSK, of full replay checkpoints every 2^15 events for books under 1,000 live orders, 2^16 under 16,000 and 2^17 above.
`read(start=, end=, rows=)` finds the event range from the seek table, decodes only the pages from the nearest checkpoint before
it and replays from there. The result is always the slice of a whole read. The index is opt-in while checkpoints are full ones,
and the layout stays experimental. Versions 1 and 2 are unchanged and remain the default. A version 3 section begins with a word
that version 1 and 2 readers reject as damage, and readers now name an unknown layout version in their error.

This is the first of two steps. The second stores checkpoints as chained deltas (each against the one before, a full one every
32 checkpoints), which on the same data costs about 1% of the file up to 16,000 live orders against 3.3 bits an event (10%) on
QQQ and 8.2 (20%) on AAPL for full checkpoints; ORSK has a version byte for it.

## Consequences
On QQQ a one-second or one-minute window reads in about 8 ms instead of a whole read's 158 ms on one thread (the full-file
checksum is 3.5 ms of that); a thin book gains 2-9x. Index files are larger (0.5% thin, 10% QQQ, 20% AAPL until the delta step),
slower to write (18-50%, the read-back check replays every checkpoint) and somewhat slower to read whole (up to about 20% with
two threads, from one Pcodec call per page). A range read trusts the checkpoint it starts from; only the section checksum guards
it, whereas a whole read with two threads checks its middle checkpoint against the replay.
