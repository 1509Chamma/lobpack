# Book-aware per-order codec: design and first estimate (round 27, 18 Dec 2026)

## Idea

A table of order events, such as Nasdaq ITCH or Kraken level3, is mostly events on orders that already exist: executions, cancels, deletes and replaces. A general column coder (Parquet, Pcodec) sees a 64-bit reference number, a side and a price on every such row. A decoder that keeps the book as it reads already knows all three once it knows which order is meant. So the codec stores:

| Event | What is stored | What comes from the book |
|---|---|---|
| add (A, F) | side; price as ticks from the best price on its own side; shares; reference as the gap from the previous add's reference | nothing |
| execute, cancel, delete (E, C, X, D) | which order, as its age rank among the stock's live orders (0 = newest); for E and X, a flag "all that is left" or else the shares; for E and C, the match number as a gap; for C, the price as ticks from the order's price | side, price, reference |
| replace (U) | which order; new reference as a gap; new shares; new price as ticks from the old price | side |

Every event also stores its type and its time gap from the previous event.

The Kraken text codec already works this way. This design carries the same idea to the table scope, so that it can be compared with Parquet and Pcodec on identical content.

## First estimate (bench/proto/orders_est.py)

Each field is costed as the entropy of its quarter-octave bin symbol plus the raw bits below the bin, which is the scheme our binned Huffman coder uses and comes within a fraction of a bit of. **This is an estimate, not a working codec.** Nasdaq ITCH, 30 Jan 2019:

| Stock | Events | Estimate, bits per event | Pcodec level 12 (measured) | Smaller by |
|---|---|---|---|---|
| QQQ | 3,448,973 | 34.1 | 42.9 | 20% |
| AA | 394,502 | 35.5 | 46.1 | 23% |
| A | 86,743 | 39.1 | 49.3 | 21% |

Where the bits go on QQQ:

| Field | Bits per event |
|---|---|
| time gap | 20.4 |
| add reference | 3.7 |
| add shares | 3.2 |
| which order | 2.9 |
| type | 1.4 |
| add price | 1.2 |
| everything else | under 1.5 together |

The time gap is now about 60% of the file, as it was on Kraken, so it is the next thing to look at (bursts of events at the same instant, or gaps with structure).

## Open points

- Build the codec in C with a round-trip check, then time it.
- A Lean proof that the book replay plus age ranks is a bijection: the decoder recovers the exact table. This sits between the round-trip proofs already done and the per-order codec.
- **Assumption to check:** the file starts with an empty book. ITCH days do, and Kraken hours use the starting-book section.

## Replay speed notes (round 54, 18 Dec 2026)

C benchmark of `ordc_inverse_cols` on QQQ (best of 7): 30.6 ns/event before; selecting the k-th newest live order in a
word with `pdep` (BMI2): 25.5. A portable byte-by-byte select was slower than the original bit-clearing loop
(35-36 ns), so builds without BMI2 keep the loop. Through `lobpack.read`, single-threaded, paired: QQQ 54.2 -> 48.0, AA 50.1 -> 44.4,
A 42.8 -> 37.4 ns/event (results/r54_itch_read_paired.json). UBSan fuzzing of this change found a rank above 2^63 passing
the bounds check as a negative number; fixed (now rejected).
