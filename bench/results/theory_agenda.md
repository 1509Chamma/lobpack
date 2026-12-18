# Theory agenda: where new mathematics can still move lobpack (18 Dec 2026)

Lead-theory round. Dev data only (OOS_PLAN.md): the eight price-level hours cached by r94 (bench/proto/r94/cache) and the
ITCH day of 30 January 2019 (bench/data/itch/ev, plus AAPL in bench/proto/r87/ev/14.ev, same day). No held-out file was
opened. Scripts, logs and raw JSON: `bench/proto/theory/`. Status labels: **measured** (a script here produced it),
**quoted** (from an earlier round's result file), **estimate**, **untested**.

## The short version

Timestamps (about 20 of 31 bits an ITCH event) are at their measured floor (r66, r92, quoted). On price levels a model that
walks the replayed book saves 12-25% of price bits and 7-17% of the file, but its adaptive coder reads 26-99x slower (r94,
r95, quoted). On per-order data the open costs are random access (stored checkpoints add 0.3-1.0 b/ev on deep books, r93,
quoted) and the long tail of order references.

Two first results from this round change the plan:

1. **The book-walk saving is a modelling gain, not an adaptivity gain (measured).** Two-pass static tables per 600 s block keep
   93-97% of the adaptive saving on four dev hours, and tables trained on another hour of the same feed match the adaptive
   coder within 0.07 b/row. The archive-profile problem of r95 is purely a decode-speed problem. Static binary rANS decodes
   the walk at 2.4-2.7 ns a decision here (r95's adaptive coder: about 7), but the walk needs 7-26 decisions a row.
2. **Checkpoints can nearly pay for themselves (estimate from measured counts).** If the end-of-segment checkpoint is coded
   first and the segment's events are coded given it (chain rule H(E) = H(C) + H(E|C) for C a function of E), surviving adds
   take their fields from the checkpoint instead of duplicating them, and deletes name their order among the orders doomed to
   die in the segment. Net index cost at 2^16 events: +0.007 (AA), +0.031 (QQQ), +0.086 b/ev (AAPL), against 0.175, 0.286
   and 0.994 for today's stored delta checkpoints (r93).

Quick checks: executions hit the front of the FIFO queue at the best price in 97.0-99.4% of cases (measured; ~0.1-0.3 b/ev,
estimate); resolution layering of price-level data does not beat a redundant coarse layer except near 1 s (estimate).

## Ranking by expected value

EV = expected saving × probability it holds in real bytes and timings, over effort (S < 1 round, M = 1-2, L = 3+).

| Rank | Direction | Expected gain | P | Effort | Status |
|---|---|---|---|---|---|
| 1 | 3b. Layered (conditional) checkpoints, per-order | index 0.29-0.99 → ~0.03-0.09 b/ev; index default-on | 0.7 | M | estimate measured; codec untested |
| 2 | 4a. Queue-aware execution references | ~0.13 b/ev QQQ, ~0.3 b/ev A | 0.9 | S | hit rate measured; bytes untested |
| 3 | 1. Static book-walk coding, price levels | 3-12% of file | 0.5 | L | compression measured; speed partly measured |
| 4 | 3a/5. Coarse change layer, price levels (10-60 s) | coarse reads touch 0.6-7% of rows for +1-4% | 0.8 | M | counts measured; timings untested |
| 5 | 2. Floors and theorems | precision of claims | 0.8 | M | untested |
| 6 | 3c. Query structures on compressed data | unknown | 0.4 | L | untested |
| 7 | 4b. Other event representations | small | 0.3 | M | untested |
| 8 | 6. Cross-venue / cross-asset | ≤0.25% (r92) | 0.2 | M | negatives quoted |

---

## 1. Fast context-modelled entropy coding (price levels)

**Question.** Can the book-walk model of r94/r95 be decoded at close to static-table speed?

**Literature.** Interleaved rANS coders share one stream with no metadata; 2-way scalar 1.6-1.9x and 8-way SSE4.1 2.2-2.8x
over serial ([Giesen 2014](https://arxiv.org/abs/1402.3392)). Recoil decodes one rANS stream from many split points by storing
intermediate states and symbol indices, 0.13% overhead at 16 splits, ICPP 2023 ([Lin et al.](https://arxiv.org/abs/2306.12141)).
AV1 codes M-ary symbols against adaptive CDFs scaled to 2^15 ([AV1 overview](https://arxiv.org/pdf/2008.06091)). itchpress uses
an adaptive binary range coder and order-2 context coding at about 51 MB/s and names the book replay as its limit
([itchpress](https://github.com/ArkaKhorchidian/itchpress)). A two-part (static) code costs about −log P(data|θ̂) + (k/2) log n
([Grünwald 2004, §2.4.2](https://arxiv.org/pdf/math/0406077)), the same order as an adaptive code's learning cost.

**New for order books?** The tools are known; a book-walk model (rank, age, size of each level passed) with static tables, and
how much of its gain needs per-level context, are not in the literature found.

**Measured** (`staticgap.py`; price bits/row = walk + removed flag + offsets; 6 bits per stored probability, 64 logit levels):

| Hour (rows used) | lobpack (r94) | adaptive | static per block | trained other hour | O(1) rank code | adaptive saving kept |
|---|---|---|---|---|---|---|
| cb_ETH_09 (hour) | 6.03 | 5.262 | 5.314 | 5.262 | 5.951 | 93% |
| cb_BTC_09 (2 blocks) | 10.82 | 8.005 | 8.092 | 8.074 | 8.771 | 97% |
| by_BTC_09 (3 blocks) | 5.31 | 4.090 | 4.130 | 4.098 | 4.830 | 97% |
| by_ETH_10 (3 blocks) | 4.27 | 3.617 | 3.660 | 3.614 | 4.038 | 93% |

In-sample static entropy without table cost is below the adaptive cost in all four hours (walk 3.613 vs 3.652, 4.438 vs 4.466,
3.082 vs 3.115, 3.284 vs 3.325), so nothing inside a 10-minute block is left for adaptation; static pays only table description
and quantization (0.04-0.09 b/row), and trained tables remove it. A venue-level codebook is a sound design.

**Speed, measured** (`hazard.c`, cb_ETH_09, 17.45 M decisions, contexts read from an array so book bookkeeping is excluded):
static binary rANS 2.44-2.74 ns/decision, 30.5-34.4 ns/row (walk + flag), bit-exact. 4-way interleaving: no gain. lobpack reads
a whole row in 6.7-9.4 ns (r95). Decisions/row: 11.5 cb_ETH, 26.4 cb_BTC, 7.9 by_BTC.

*Hazard-walk coding* (derivation, measured): P(stop at step d) = p_d ∏_{i<d}(1−p_i), so one symbol for the stopping step has
exactly the binary decisions' code length. Integer form rem_{d+1} = rem_d − ⌊rem_d·p_d/2^16⌋, escape when rem < 64: 4.4730 b/row,
bit-exact. **Refuted as a scalar speed trick** (45-51 ns/row); open only as a SIMD prefix product.

*Depth cut* (`depthcut.py`, measured): per-level context for the first d levels only. Walk bits 4.144 (d=0), 4.010 (1), 3.946 (2),
3.847 (4), 3.779 (8), 3.750 (12) vs 3.699 full. d=4 keeps half the context gain with ~4.3 sequential decisions/row; d=8 82% with ~6.

**Expected gain** (estimate): full walk 4-12% of the file at 3-8x today's price-stream read; d=4 on cb_ETH 3.1% of the file.
**Verify:** C decoder with real book state, exact on 8 dev hours, paired timings. Lean: hazard-walk identity (log of a product).
**Risk:** book bookkeeping may dominate (r95: 84-107 ns/row encoder side incl. size lists).

## 2. Model-based floors (untested)

Queue-reactive model: intensities depend only on the book state within constant-reference-price periods
([Huang, Lehalle, Rosenbaum](https://arxiv.org/abs/1312.0563); JASA 110(509) 2015, Cont-Stoikov-Talreja OR 58(3) 2010 per
[RePEc](https://ideas.repec.org/a/taf/jnlasa/v110y2015i509p107-122.html)); Hawkes review ([Bacry et al. 2015](https://arxiv.org/abs/1502.04592));
token-level generative LOB models report "low perplexity" without a bits figure on the abstract page ([Nagy et al. 2023](https://arxiv.org/abs/2309.00638)).
A fitted model is a code: its cross-entropy is an upper bound, never a floor. r94's walk already is a queue-reactive code.
Provable floors: (i) *noise floor*: if X = 2^b·H + L, L uniform and independent of H and the past, H(X|past) = H(H|past) + b
(needs an independence test on r66/r92's uniform low bits); (ii) conditional counting bounds for order naming.

## 3. New structures for the book

### 3b. Layered (conditional) checkpoints, per-order — rank 1

**Literature.** Successive refinement ([Equitz and Cover 1991](https://isl.stanford.edu/~cover/papers/transIT/0269equi.pdf));
hierarchical B pictures give temporal scalability and ~10% better coding efficiency
([Fraunhofer HHI](https://www.hhi.fraunhofer.de/en/departments/vca/research-groups/video-coding-technologies/research-topics/past-research-topics/scalable-video-coding-in-h264-avc/hierarchical-prediction-structures.html));
Timeline Index: event list plus bit-vector checkpoints, delta checkpoints only suggested
([Kaufmann et al., SIGMOD 2013](https://opus.bibliothek.uni-augsburg.de/opus4/frontdoor/deliver/index/docId/60214/file/SIGMOD2013-timeline.pdf)).
Order-book patents: key books plus intervening events ([US20190188794A1](https://patents.google.com/patent/US20190188794A1/en),
abandoned) and persistent structures with deltas ([US11797480B2](https://patents.google.com/patent/US11797480), no compression
claimed). None codes events conditioned on the next checkpoint.

**Derivation.** Segment of K events, live set L_a at start, L_b at end. Layer 1: survivor bitmap over L_a (entropy |L_a|·h(σ))
plus orders added and still live at the end (fields stated once). Layer 2 given layer 1: each add carries "survives?" (h(π) an
add); a surviving add takes its fields from layer 1; a delete/replace/full execution names its order by recency rank among the
live orders not in L_b. Net = bitmap + flags − rank saving; today's delta checkpoints pay bitmap + survivors' fields again +
full checkpoints.

**Measured counts, estimated costs** (`doomed.py`, bin-code estimator on both sides; `log_doom_*.txt`):

| Stock | K | rank b/ref all → doomed | saving | bitmap | flags | **net b/ev** | stored today (r93) |
|---|---|---|---|---|---|---|---|
| AA (~250 live) | 2^14 | 5.55 → 5.49 | 0.031 | 0.015 | 0.045 | **+0.029** | 0.175 (2^15) |
| AA | 2^16 | 5.55 → 5.52 | 0.015 | 0.004 | 0.018 | **+0.007** | |
| QQQ (~6,500) | 2^14 | 5.47 → 5.32 | 0.076 | 0.077 | 0.080 | **+0.081** | |
| QQQ | 2^16 | 5.47 → 5.41 | 0.032 | 0.024 | 0.040 | **+0.031** | 0.286 (2^16) |
| AAPL (~37,000) | 2^14 | 6.91 → 6.52 | 0.206 | 0.220 | 0.138 | **+0.152** | |
| AAPL | 2^16 | 6.96 → 6.72 | 0.131 | 0.104 | 0.112 | **+0.086** | 0.994 (2^17) |

AAPL's 99th-percentile rank falls from 32,082 to 9,872. Only 0.4-10% of adds survive their segment. Layer 1 over a day is about
the number of survivors (20k-80k entries), so any segment's start state comes from layer 1 alone, with no full checkpoints.
Caveats: survivors whose size changed need a flag; partial executions kept the all-live rank; same estimator both sides.
**Verify:** two-layer codec, exact on 11 dev stocks + AAPL, real bytes vs ORSK v2, r93's paired range-read protocol. Lean:
chain rule for a function of the source; decoder reconstruction given layer 1; rank in a subset ≤ rank in the whole.

### 3a/5. Resolution layering, price levels (counts measured, costs estimated; `layers.py`)

| Hour | Δ | layer-1 entries / rows | changed-price set | last-touch flags |
|---|---|---|---|---|
| cb_ETH_09 | 1 s | 28.0% | 1.255 b/row | 0.911 |
| cb_ETH_09 | 10 s | 7.1% | 0.276 | 0.538 |
| cb_ETH_09 | 60 s | 2.0% | 0.080 | 0.242 |
| by_BTC_09 | 1 s | 19.5% | 0.441 | 0.748 |
| by_BTC_09 | 10 s | 3.4% | 0.061 | 0.339 |
| by_BTC_09 | 60 s | 0.6% | 0.012 | 0.180 |

On cb_ETH_09 (18.65 b/row) layering costs ~2.2 b/row at 1 s vs ~3.6 for a redundant change layer (r84a measured 26%), but at 60 s
it is worse (~0.32 vs ~0.24 b/row): "last touch?" carries close to a bit where top levels flicker. Plan: a redundant change
layer at 10-60 s (1-4%), no layering. Contrast with 3b: few adds survive a segment, so pointer flags are nearly free there.

### 3c. Query structures on compressed data (untested)

Compact temporal-graph structures answer snapshot queries at ~18-190 bits per contact
([Brisaboa et al., arXiv 1812.11244](https://arxiv.org/pdf/1812.11244); review [Brito et al. 2022](https://arxiv.org/abs/2204.12468));
quasi-succinct monotone sequences with expected constant-time operations ([Vigna, arXiv 1206.4300](https://arxiv.org/abs/1206.4300)).
Per-price Elias-Fano update-time lists would answer depth-at-price by one predecessor search, but cost more per entry than
lobpack's whole row, so only as an index over the coarse layer. Park until a query mix exists.

## 4. Event representations

**4a. Queue-aware executions (measured hit rates; `queuefront.py`).** Executions are 1.49% (AA), 4.88% (A), 1.62% (QQQ) of events;
the executed order is the FIFO head at the best price in 99.2%, 99.4%, 97.0%. A flag (h(0.97) ≈ 0.19 bits) replaces a 6.6-8.5 bit
rank (Elias-gamma proxy): ≈0.13 b/ev QQQ/AA, ≈0.3 b/ev A (estimates). Lean: in a FIFO book an execution at the best price removes
the queue head. **4b** (untested): message rows are already sorted-set gap codes near log2 C(n,m); low expected gain.

## 6. Cross-venue (quoted negatives)

r92: ≤0.05 b (QQQ, market's last event), 0.01-0.31 b (ETF pairs) for timestamps. Untested: venue lead-lag of best prices.

---

## Plan

| Round | Hypothesis | Success | PR if |
|---|---|---|---|
| T1 | 3b keeps ≥80% of the estimate in real bytes | ≤ +0.1 b/ev QQQ, ≤ +0.15 AAPL at 2^16; exact; range reads ≤ r93 | replace ORSK v2; index default above 2^20 events |
| T2 | 4a exact and ≥0.1 b/ev on QQQ | real bytes; misses classified | ≥0.1 b/ev, no read slowdown |
| T3 | static walk reads ≤3x today's | C decoder, d ∈ {4, 8, ∞}, paired timings | −3% cb_ETH and −8% cb_BTC at ≤2x read |
| T4 | ≤5 sequential decode steps/row at ≤0.1 b/row loss | SIMD prefix product or multi-symbol remainder | feeds T3 |
| T5 | coarse change layer ≥10x faster 1-min paths at ≤4% | timed on 8 dev hours | snapshot-layer section |
| T6 | Lean: noise floor, chain rule, FIFO head, hazard identity | builds, no sorry | PROOFS.md rows |

All dev-only; the frozen OOS run decides what ships.

## Files

`bench/proto/theory/`: `book_log.py`, `staticgap.py`, `dump_dec.py`, `hazard.c`, `depthcut.py`, `doomed.py`, `queuefront.py`,
`layers.py`; logs `log_*.txt`; JSON `sg_cbeth.json`, `sg_cbbtc.json`, `sg_by.json`.
