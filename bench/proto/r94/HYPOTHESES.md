# r94 hypotheses: where are the non-size bits of a price-level file? (written before measuring)

Data: the eight price-level hours in bench/data/held (Coinbase BTC/ETH 09h+21h, Bybit BTC 09h+21h, ETH 10h+21h), all
development data (OOS_PLAN.md). Bits and correctness only, no timings.

## Literature (brief)
- Queue-reactive model (Huang, Lehalle and Rosenbaum 2015, arXiv 1312.0563): event intensities at a level depend on the
  current book state (queue sizes, level index from the reference price). For coding this suggests the level an update hits
  is predictable from its rank/distance from the best and from the state of the book, not just from a tick step.
- Zero-intelligence / placement studies (Bouchaud, Mezard and Potters 2002; Zovko and Farmer 2002; Potters and Bouchaud 2003):
  incoming limit prices relative to the best follow a heavy (power-law) distribution, and order lifetime depends on distance
  from the best. So the distance-from-best distribution is heavy-tailed: bins with raw low bits are appropriate, and an
  adaptive model mostly sharpens the head (best and the first few levels).
- Hawkes extensions of QR (e.g. arXiv 1901.08938): event clustering in time; receive-time gaps given previous gaps carry some
  information but r92 found only 0.1-0.4 bits/event on ITCH timestamps.
- Market-data compression patents (Trading Technologies, US 7,739,184 / 8,473,405): adaptive probability models of changes
  in best price and depth, arithmetic coded. No published per-stream floor for depth feeds found.

## Hypotheses
H1. After sizes, prices (which level changes + the removed flag) are the next biggest stream group: 20-35% of the file;
    times 10-20%; counts per side under 6%.
H2. A sequential adaptive model of lobpack's own price symbols with simple contexts (row index within side, the previous
    step's bin, previous row removed, side) saves 10-20% of price bits.
H3. A book-aware model (replayed book: code the level as "existing level k steps away from the reference" vs "new price in
    a gap", with rank-from-best and time-since-last-change as contexts, removed flag given the level) saves 25-40% of price
    bits on Coinbase (deep, sparse full book: tick steps are long, ranks short) and less (10-25%) on Bybit (dense top-50).
H4. Counts per side: an adaptive model given the previous message's count and the other side's count saves under 15% of
    count bits; small in % of file.
H5. Receive time: the 10-bit ns remainder is close to incompressible (>=9.5 bits) if the recorder clock has ns resolution;
    the gap given previous gaps saves under 5% of gap bits.
H6. Exchange-time offset: the offset given the previous offset (latency is autocorrelated) saves over 30% of offset bits.
H7. A static per-block table coder with contexts (lobpack's design) gets most of the adaptive gain for counts and times
    (small alphabets), but under half of the book-aware price gain, which needs a replayed book in the reader.
H8. The largest realistic single gain after sizes is in prices (book-aware), not times.
