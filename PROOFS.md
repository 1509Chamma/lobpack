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

The classical results are not new mathematics; they are here because the format's lower bounds rest on them. To check them:
`cd proofs && lake exe cache get && lake build`.

## Measured but not proved (open problems)

Each of these is something the benchmark measured on real data (`bench/results/`) and nobody, as far as I know, has proved or
explained. Any of them would make a short paper.

1. **Timestamps are mostly noise.** On Nasdaq ITCH, the gap between events costs about 20 bits, and its low bits are uniform:
   the best of several adaptive models gets within 0.4 to 0.45 bits an event of what lobpack spends (`r66_timestamp_floor.txt`).
   Open: a model of order arrival under which this floor can be stated and proved, and whether events in other stocks lower it.
2. **The order an event acts on is almost always a recent one.** Counting each stock's live orders from the newest, 96.0% of
   executions, cancels, deletes and replacements on a whole Nasdaq day act on one of the 64 newest and 98.7% on one of the 128
   newest (median rank 6; QQQ 92.3% and 97.0%), yet the tail is long in deep books: the 99th percentile rank is 31,847 on AAPL
   (`r84b_market_scale.txt`). Open: the distribution of this
   recency rank, and a matching bound on the bits needed to say which order an event acts on.
3. **Sizes at a price come back.** On Bybit, a level's size is often exactly its size before the last change ("back to the size
   before" covers up to 38% of rows on ETH). Open: why, and how much of a level's size history is predictable in principle.
4. **How often to checkpoint a replay.** Storing the book's state every K events lets a reader start mid-file and replay on
   several cores, at a cost in size. A model of the best K (it should depend on the number of live orders and the replay cost)
   is being measured now; a proved trade-off curve is open.
5. **How close is a replayed book to the floor?** lobpack and itchpress both store only what a replayed order book fails to
   predict. Open: a lower bound for any lossless coder of an order-book event stream, given the book.
