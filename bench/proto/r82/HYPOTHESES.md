# Aggregation study: hypotheses written before measuring

Question (user, 18 Dec): when a researcher keeps the book only every 1 s or 5 s, how much smaller is the data, and does the
format's lead over Parquet, Arrow and Pcodec grow there?

H1. Most of the reduction comes from aggregation itself and is open to every format: sampling every 5 s keeps a small share of
    the updates, so Parquet on the sampled table is already many times smaller than Parquet on every update.
H2. On whole snapshots (every level of the top D, every sample) lobpack's lead over Parquet GROWS, because consecutive snapshots
    repeat most levels and lobpack's size coding ("copy", "back to what it was") and price steps exploit that, while Parquet sees
    long columns of near-repeats that zstd only partly removes.
H3. On changes between snapshots the lead stays near the 2x seen on raw updates: such a table looks like the raw update stream.
H4. Changes between snapshots are much smaller than whole snapshots in every format (most levels do not change in 1-5 s), so the
    best practical recipe is changes-only, whatever the format.
H5. Deeper books (full depth) carry mostly static levels far from the mid, so whole snapshots at full depth are dominated by
    repeated rows; there H2's effect should be largest.
