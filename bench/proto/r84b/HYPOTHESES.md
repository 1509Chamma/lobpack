# Round 84b: the live book at full-market scale (Nasdaq ITCH 5.0, 30 Jan 2019, all 8,695 stocks)

Written before measuring. One streaming pass over the whole day; no timings of the format.

## Related work (brief search)
- SEC quote-lifetime data highlights: nearly all orders are cancelled or traded within ~10 minutes, over a third live at least 5 s,
  a quarter of cancels come within 50 ms. Lifetimes are heavy-tailed (power laws reported by Challet and Stinchcombe 2001,
  q-exponential cancellation times on LOBSTER/Nasdaq data, arXiv 2306.00093).
- itchpress and the usual ITCH book builders replay the whole interleaved feed with one global ref -> order table, so their
  working set is the market-wide live set; lobpack replays each stock alone.
- Nothing found that reports live-set survival between checkpoints or recency ranks of referenced orders across a whole market.

## Definitions
- Live order: added (A/F or the new ref of U) and not yet deleted (D), replaced away (U), or fully executed (E/C to zero shares).
- Recency rank of a referenced order = 1 + number of that stock's live orders added after it (1 = newest), as in ordc.c.
- Checkpoint j of a stock = its live set after its own j*K-th event. Survival = share of the live orders at checkpoint j that were
  live at checkpoint j-1 (same ref). Delta estimate = L(j-1) bits (survivor bitmap) + 35 bits per new live order; full = 35 * L(j).

## Hypotheses
H1 (working set). The global live-order count peaks at 1-5 million, during regular hours. The largest single stock's peak is
   under 2% of the global peak (under 100k orders), so per-stock replay keeps a working set 50x+ smaller than an interleaved
   whole-market replay. The sum of per-stock peaks is within 1.5x of the global peak (stocks peak at broadly similar times).
H2 (survival). Survival rises with activity. Among stocks with >= 2^15 events, the top activity decile keeps >= 85% of live orders
   across 2^14 events (delta <= 20% of full); the lowest eligible deciles keep 50-70% (delta 40-60%), like AA. At 2^16 survival is
   5-15 points lower than at 2^14 in every decile. QQQ (95%/6% at 2^14) is near the top of the market, not typical.
H3 (recency). Market-wide, >= 50% of references hit one of the 64 newest live orders and >= 65% one of the newest 128;
   median rank <= 20. The pattern holds in every decile; thin stocks are even more concentrated (their books are small),
   while the p99 rank grows with book size and is largest in the top decile.
