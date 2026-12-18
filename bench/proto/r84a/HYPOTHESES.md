# Snapshot layout: hypotheses (written before measuring)

Question 8 of bench/LITERATURE_GAPS.md: store sampled whole snapshots (every 1 s / 5 s, top 10 / top 50 / full depth) so that a
reader gets the whole snapshots back exactly, but at the size of the changes between them or less.

## Prior art (brief web check, 18 Dec 2026)

- Video coding: key frames (I, coded alone) and predicted frames (P, coded against the previous frame); encoders choose the frame
  type adaptively, forcing a key frame on a scene change where the difference to the previous frame is too large, and use motion
  compensation so that content that only moved is described by a motion vector instead of being coded again. The window shift of a
  top-D book is the book's analogue of global motion: the content (levels) has not changed, only its position in the window.
- Market data tooling: L2 "delta book" tapes (for example flox's delta-book encoder, SixtantIO's hum) store a full snapshot then
  only the levels that changed (size 0 = remove), with anchor snapshots at a fixed cadence for seeking. That is the r82 "changes"
  table plus periodic key frames; none of the ones found treats a top-D window shift specially.
- Time-series databases (Gorilla, TimescaleDB, ClickHouse): each value is coded against the same series' previous value (delta,
  delta-of-delta, XOR), with a one-bit "unchanged" case. For a book, the "series" is a price level, so a size coded against the
  same price's size in the previous snapshot is the direct analogue; unchanged levels should cost about a bit or less.
- Networked games (Fiedler, snapshot compression): delta against a baseline snapshot that both ends hold, with a per-object
  "unchanged" bit. Same idea, again with no shift handling.

## Hypotheses

H1. Changes fed to the level codec, with whole snapshots handed back by replaying them (design a), reproduce r82: about 3x smaller
    than whole snapshots on Coinbase full depth every 1 s, and larger than whole snapshots on top 10 and top 50.
H2. Choosing per block whichever of whole or changes is smaller (design b) is never worse than either and gains little beyond the
    better of the two, because the winner is the same for (almost) every block of a given table.
H3. Coding a window shift implicitly (design c: the decoder drops the top k remembered levels, applies the stored changes, and keeps
    the top n; levels that only slid out of the window cost nothing) makes changes smaller than whole snapshots at top 10 and top 50
    too. Expected: at least 1.5x smaller than whole snapshots at top 50 every 1 s on Coinbase, and smaller at top 10.
H4. Keeping a memory of levels that slid out of the window (so a level that slides back in with the same size costs nothing)
    helps further when the best price oscillates by a tick or two, which is common at 1 s, by at least 10% at top 10.
H5. At 5 s the gains of every changes design shrink (more of the book changes between snapshots), so whole snapshots win more
    often, and the best layout's gain over whole snapshots is about half of the 1 s gain.
H6. The best design beats Parquet zstd-3 on whole snapshots by at least 3x at Coinbase full depth every 1 s (r82: 3.1x for plain
    changes) and keeps lobpack's ~2x lead or better at top 10 and top 50.
