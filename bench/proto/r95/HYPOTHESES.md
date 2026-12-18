# r95 hypotheses: is an "archive profile" (adaptive arithmetic-coded prices and sizes) worth it? (written before measuring)

Data: DEV price-level hours only (bench/data/held via harness.tables; OOS_PLAN.md). Prototype in C, one thread.

## Literature (brief)
- LZMA codes everything with an adaptive binary range coder: 11-bit probabilities updated by a shift (p += (2048-p)>>5),
  32-bit range, normalisation byte-wise. One multiply and a branch per binary decision; decoders run at very roughly
  10-30 ns per coded bit-decision chain in practice (LZMA decodes tens of MB/s of output).
- CABAC (H.264/HEVC): the same idea with a finite-state probability estimator and "bypass" bins at p = 0.5 for
  near-uniform low bits, which are much cheaper than context-coded bins; throughput is limited by the serial
  context-update feedback loop, which is why HEVC cut context-coded bins per symbol.
- PAQ/lpaq/cmix: logistic (stretch/squash) mixing of many bit predictions, plus SSE/APM. Each extra model costs time
  linearly; paq8/cmix run at KB/s, lpaq at a few MB/s. Mixing 2-3 inputs per bit is the cheap end.
- Strutz and Rischke (arXiv 2601.06120): adaptive multi-symbol range coding with fast adaptation; division replaced by
  shifts. Multi-symbol coders avoid binarisation but need cumulative-frequency updates.
- Ideal code length (-log2 p) is approached within ~0.01-0.1% by a 32-bit range coder on long sequences; the larger real
  losses are model differences between an idealised estimator (float counts, KT/PPMC escapes, Bayesian mixtures) and
  a practical integer one (shift-updated 12-16-bit probabilities, binarised symbols).

## Hypotheses
H1. A real binary adaptive coder with r94's book-walk contexts gets within 3% of r94's ideal price bits (Coinbase BTC 8.1,
    ETH 5.3, Bybit BTC 4.1 b/row), i.e. it keeps at least 80% of the estimated 12-25% price saving.
H2. A real coder for sizes built on r91's best single ingredients (level history index j, order-cancel, copy from recent
    sizes, digits base) without a full Bayesian mixture saves less than r91's mixture: 4-10% of size bits on Bybit, and
    0-5% on Coinbase ETH (where lobpack's copy/dollar kinds are strong and the r91 gain needed lobpack's own code mixed in).
H3. Whole file (other streams as lobpack codes them today): the archive profile is 5-9% smaller than lobpack on Bybit and
    3-7% smaller on Coinbase, under the 9.5% / 14.5% idealised estimate.
H4. Blocks stay independent: book and models reset per 600 s block at no meaningful cost (r94 found 0.0-0.4%).
H5. Decode speed of the prototype: 60-150 ns per row (book replay with a walk over levels plus ~10-20 adaptive binary
    decisions per row), i.e. 6-15x slower than lobpack's hot read (8-10 ns/row) and 2-4x slower than its cold read at
    100 MB/s (36 ns/row). Encode about the same as decode (symmetric coder).
H6. Recommendation expected: worth it only if the whole-file saving is >= 8% at <= 10x hot-read cost; otherwise no, or
    defer to an optional general-purpose post-pass.
