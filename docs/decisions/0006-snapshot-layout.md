# 0006. Sampled books get their own layout, stored as changes between snapshots where that is smaller

**Status:** Accepted (December 2026)

## Context
Many people do not keep every update of the book: they sample it every second or every few seconds and store whole snapshots,
each listing every level of the top D or of the whole book. Stored as they are, deep snapshots repeat almost everything: between
two samples most deep levels keep their size. Stored as the changes between snapshots, a Coinbase ETH-USD book at full depth
sampled every second takes a third of the space, and every five seconds a little over half; at the top 10, where nearly every
level changes between samples, the changes are larger than the snapshots (`bench/results/r84a_snapshot_layout.txt`).
Users still want the snapshots back, not the changes.

## Decision
`lobpack.write(df, layout='snapshots')` takes the same columns as the `levels` layout, where every message is a whole snapshot
in book order, and `lobpack.read` gives back exactly those snapshots. The file is a levels file whose ten-minute blocks are each
written both ways, keeping the smaller: whole snapshots, or changes (flag bit 17 of the block header). A changes block starts
with a whole snapshot, so blocks stay independent (decision 0002). The file description says `"layout": "snapshots"`.

The layout is a separate name rather than an option of `levels` for three reasons. The table means something different (each
message is a whole book, not an update), so a reader must rebuild changes blocks before handing rows back. A reader that does not
know the name refuses the file with an error, where a `levels` reader that ignored the new flag would hand back the changes as
if they were the snapshots. And the writer can check what the layout needs: rows of each message in book order, each price once.
`'auto'` never picks it, because a table of snapshots and a table of updates have the same columns.

The first version uses the plain change rule (a level is stored when its size differs from the snapshot before; size 0 when it
is gone). The research also tried a rule that shifts a top-D window when the best price moves; it is 2.5 to 3.3% smaller at the
top 50 every second and no better at full depth, and needs a side stream, so it is left for later.

## Consequences
On the measured tables the layout is 3.07x smaller than `levels` at Coinbase full depth every second and 1.87x every five
seconds, 1.5% smaller at Coinbase top 50 every second, and at most 2 bytes larger elsewhere (it keeps whole blocks there).
Changes blocks read about 10% slower than whole blocks at full depth and up to 30% slower at the top 50, because each snapshot
is rebuilt from the one before; writes take 1.3 to 2 times as long, because every block is encoded both ways
(`bench/results/r85_snapshot_layout_engineering.txt`). Reading a time range starts at the key frame of its block, as before.
A snapshot that lists a level with size 0 cannot be told from a removal, so its block is always written whole. Files in the
other layouts are unchanged. Readers from before this version refuse `snapshots` files with an error, and this version's
codec refuses a changes block anywhere outside this layout.
