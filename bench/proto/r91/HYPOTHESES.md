# r91: how far are lobpack's size bits from what the data allows? (written before measuring, 18 Dec 2026)

Data: the two price-level hours the earlier rounds used as development data (r82, r84a): Coinbase ETH-USD 09h and Bybit
BTCUSDT 09h of 10 Dec, every update (raw feed rows), prices and sizes divided by their common divisor as obf.write does.
Only rows that keep a level (size > 0) carry a size; removals are a flag in the price symbol and are not counted here.

## What the literature says (brief check)

- Order sizes cluster at round numbers (Challet and Stinchcombe 2001 on Island; Mu et al. 2009; Hotspot FX modal size 1M;
  Jain and Firoozye 2023 on AAPL: 60% of limit orders are 100 shares), and the limit-order size distribution is close to
  uniform in log-size (Bouchaud, Mezard, Potters 2002). Queue-reactive work (Bodor and Carlier 2024, SAQR; MDQR 2025) finds
  that cancel and market order sizes depend on the queue size. For a level-2 feed the observed quantity is the queue
  size, whose change is an order size: so the change at a level should cluster on round amounts and on "the whole queue".
- No published work found on compressing market-depth sizes specifically; ByteGen / LOBERT model LOB messages generatively
  but report likelihoods on order-level (LOBSTER) data, not level sizes.
- PPM (Cleary and Witten 1984; Moffat 1990 PPMC escapes) and context mixing (Mahoney 2005 PAQ; Mattern 2012 geometric
  mixing) are the standard adaptive tools; Howard and Vitter's fast PPM and table-based adaptive range coders (Strutz and
  Rischke 2026) put an adaptive coder at a few table lookups plus a count update per symbol, against one table lookup for
  a static Huffman/tANS decode.

## Hypotheses

H1. lobpack's size bits per kept row are about 9-11 on Coinbase (mostly 'digits' kind: sizes are fresh values) and about
    5-7 on Bybit (mostly 'change at this price' / 'back to before').
H2. An adaptive model of the exact size given the level's own history (last 2-3 distinct sizes at the same price, as
    candidates, else a fallback) beats today's coder by 10-20% on Bybit and under 5% on Coinbase: Coinbase level sizes are
    sums of many orders and rarely recur exactly; Bybit sizes come back (PROOFS open problem 3).
H3. The previous size at the same price as a context for the *global* value (transition counts prev -> new) adds little
    beyond the history-candidate model: the useful information is "which of the recent values", not the joint table.
H4. Distance from the best price (in ticks, log buckets) is worth under 0.3 bits per size on its own as a context for the
    fallback value model, but more as a context for the candidate choice (top-of-book levels flicker more).
H5. Round-lot structure (trailing decimal zeros, value / lot) is already exploited by the digits kind; an adaptive model
    of trailing zeros given the level adds under 0.2 bits.
H6. A mixture (online weights) of the history, delta and global models is the best and lands 15-25% below lobpack on Bybit
    and 3-8% on Coinbase; most of it can be had by a static two-pass coder with one extra symbol kind (a "second-before"
    or "k-th distinct before" reference), so an adaptive coder is not needed for most of the gain.
H7. Per-block reset (600 s, as lobpack's blocks) costs under 2% against a model that learns across the whole hour.
