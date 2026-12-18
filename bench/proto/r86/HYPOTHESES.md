# Round 86: per-block encoding choice by exact cost (LITERATURE_GAPS question 5)

Written before any measurement, 18 Dec 2026.

## Literature check (brief)

- BtrBlocks (Kuschewski et al., SIGMOD 2023) picks a scheme per block by compressing a sample (64-value runs, about 1% of
  the block; the Vortex port keeps a 640-value minimum) with every candidate and keeping the best ratio. Its evaluation shows
  sampling tracks the exhaustive choice closely on its columns but it has no delta or serial scheme and leaves timestamps out,
  so its accuracy result does not carry over to serially dependent codes whose state (here the slot table) starts empty.
- Pcodec decides its delta mode from about 100 consecutive values; LeCo treats optimal partitioning as NP-hard and falls back
  to heuristics. Neither studies block length jointly with the scheme choice.
- So what is open for this format is how much the sampled kind rule, the 3% read-speed threshold, the entropy estimate that
  picks the step option and the fixed 10-minute block length each cost in bytes, measured against encoding every option.

## What the writer does today (obf/obf6.py `write`, 0.27.x)

- Kinds encoded: plain and 'undo' (slot + back-to-before). 'slot' without undo (slot=True) is never tried.
- Kind rule: 10% prefix of the first block of each 6-block group, encoded both ways; < 0.955 undo only, > 1.03 plain only,
  else both full encodes and undo kept only if < 0.97 x plain.
- Step option: inside encode_block, by an entropy estimate of the low-bits stream (`_shift`), not by coded bytes.
- refs: off unless asked for (per file), although the block header can carry it per block.

## Hypotheses

- H1. The sampled kind rule loses nothing against the same rule with full information (both kinds encoded, 3% threshold):
  0 blocks where it picks a different kind on the 8 hours (round 67 found identical bytes to 0.27.0).
- H2. Choosing every option per block by exact coded size (kind in {plain, slot, undo} x step in {exch-delay, step} x refs
  in {off, on}) saves less than 1% against today's writer on every hour; most of what it saves comes from dropping the
  3% threshold and from refs, not from the sampling.
- H3. The step estimate picks the larger option in some blocks, but the loss is under 0.1% of the file.
- H4. The best single fixed choice per hour is within 1% of exact per-block choice (blocks inside one hour are alike);
  one fixed choice across all hours loses several % on at least one feed.
- H5. Block length: 20 minutes is 0.5-2% smaller than 10, 5 minutes 1-3% larger (fixed per-block costs: tables, Huffman
  headers, slot tables starting empty); 60 minutes gains little more than 20.
- H6. An optimistic per-stream bound (each stream's smaller size across plain and undo, as if the format let each stream
  choose) is under 1% below the per-block exact choice, so not worth a format change.
