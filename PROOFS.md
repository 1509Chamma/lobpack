# Proofs and open problems

This file is an invitation. Everything below came out of building lobpack. Some of it is proved and machine-checked, and some of it
is measured but not proved. I don't plan to write these up as papers myself, so if you are a mathematician or a computer
scientist working on compression, market data or data structures, take any of it, prove more, write it up, and cite this
repository (see `CITATION.cff`). Opening an issue to say you're working on one is welcome but not required.

## Proved and machine-checked (Lean 4 + Mathlib, `proofs/`)

Every theorem below builds with no `sorry`; CI rebuilds them whenever `proofs/` changes.

| Theorem (file) | What it says | New? |
|---|---|---|
| `exists_length_ge_log_of_injective` (`Counting.lean`) | Any lossless encoding of N possible inputs spends at least ⌊log₂ N⌋ bits on some input. | Classical (pigeonhole), formalised |
| `entropy_le_expectedLength` (`SourceCoding.lean`) | A uniquely decodable binary code needs at least the Shannon entropy, in bits per symbol on average. | Classical (Shannon, Kraft–McMillan), formalised |
| `entropy_le_expectedLength_of_prefixFree` (`SourceCoding.lean`) | The same bound for prefix-free codes. | Classical, formalised |
| `binDecode_binEncode`, `binSub_lt_four`, `binEncode_low_lt` (`Bins.lean`) | lobpack's quarter-octave number code (a bin symbol plus raw low bits) is lossless, and its parts have the sizes the format assumes. | Specific to lobpack |
| `mtfDecode_mtfEncode` (`MoveToFront.lean`) | Naming an item by its rank among recent items (how lobpack names the order an event acts on) decodes back exactly. | Specific to lobpack |
| `varDecode_varEncode`, `varEncode_lt_256` (`Varint.lean`) | The variable-length integer code round-trips and only produces bytes. | Specific to lobpack |
| `two_sqrt_le_checkpointCost`, `checkpointCost_eq_min_iff`, `exists_floor_or_ceil_optimal`, `checkpoint_tradeoff` (`Checkpoints.lean`) | Storing an S-bit checkpoint every K events costs S/K bits per event plus c·K access work; the total is at least 2√(Sc), reached only at K = √(S/c), and over whole numbers the best K is ⌊√(S/c)⌋ or ⌈√(S/c)⌉. | Classical (AM–GM, the Young/Daly interval), formalised |
| `deltaCost_le_fullCost_iff`, `fullCost_sub_deltaCost`, `deltaCost_eq_base_add` (`DeltaCheckpoints.lean`) | A delta checkpoint (one survivor bit per old live order plus new orders in full) is no larger than a full one exactly when at least one old order in b survives, b being the bits per order in full; its size is the old live count plus (1 − survival) times a full checkpoint. | Specific to lobpack |
| `chainCost_le_allFullCost_of_survival`, `allFullCost_sub_chainCost` (`DeltaCheckpoints.lean`) | A chain of deltas between consecutive checkpoints costs no more than full checkpoints throughout whenever each step keeps at least a 1/b share of its live orders (2.9% at 35 bits an order), and saves exactly the sum of the per-step savings. | Specific to lobpack |
| `exists_logb_le_length`, `logb_le_expectedLength_uniform` (`OrderNaming.lean`) | Any uniquely decodable code that names one of n live orders spends at least log₂ n bits on some order, and at least log₂ n on average if all are equally likely. | Classical (Kraft–McMillan), formalised |
| `expectedLength_twoPartCode_le`, `entropy_le_twoPart`, `recency_example` (`OrderNaming.lean`) | A flag bit plus a rank among the k newest orders (else among all n) is prefix-free and averages at most 1 + π⌈log₂ k⌉ + (1 − π)⌈log₂ n⌉ bits when a share π of references hit the k newest: with 96% in the 64 newest and up to 8,192 live orders, at most 7.28 bits against 13 for a flat rank. | Specific to lobpack |

The classical results are not new mathematics; they are here because the format's lower bounds rest on them. To check them:
`cd proofs && lake exe cache get && lake build`.

## Measured but not proved (open problems)

Each of these is something the benchmark measured on real data (`bench/results/`) and nobody, as far as I know, has proved or
explained. Any of them would make a short paper.

1. **Timestamps are mostly noise.** On Nasdaq ITCH, the gap between events costs about 20 bits, and its low bits are uniform:
   the best of several adaptive models gets within 0.4 to 0.45 bits an event of what lobpack spends (`r66_timestamp_floor.txt`).
   Events in other stocks do not lower it: across the whole development day, the market's last event, related listings, ETF
   pairs and order lifetimes each save at most a few hundredths of a bit (`r92_timestamps.txt`). Open: a model of order arrival
   under which this floor can be stated and proved.
2. **The order an event acts on is almost always a recent one.** Counting each stock's live orders from the newest, 96.0% of
   executions, cancels, deletes and replacements on a whole Nasdaq day act on one of the 64 newest and 98.7% on one of the 128
   newest (median rank 6; QQQ 92.3% and 97.0%), yet the tail is long in deep books: the 99th percentile rank is 31,847 on AAPL
   (`r84b_market_scale.txt`). Open: the distribution of this
   recency rank, and a matching bound on the bits needed to say which order an event acts on.
3. **Sizes at a price come back.** On Bybit, a level's size is often exactly its size before the last change ("back to the size
   before" covers up to 38% of rows on ETH). Open: why, and how much of a level's size history is predictable in principle.
4. **How often to checkpoint a replay.** Storing the book's state every K events lets a reader start mid-file and replay on
   several cores, at a cost in size. The single-level trade-off is now proved (`Checkpoints.lean`), and so is when a delta
   checkpoint or a chain of them beats full ones (`DeltaCheckpoints.lean`). Open: the best design when survival decays with the
   spacing and the replay cost grows with the number of live orders, and bounds for deltas that also store survivors' changed
   sizes (`r80_checkpoint_spacing.txt`, `r87_random_access.txt`).
5. **How close is a replayed book to the floor?** lobpack and itchpress both store only what a replayed order book fails to
   predict. Open: a lower bound for any lossless coder of an order-book event stream, given the book.
