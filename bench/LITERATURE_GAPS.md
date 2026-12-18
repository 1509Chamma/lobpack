# Open questions in fast lossless compression that this format can attack

Literature round of 18 December 2026 (round 59). Each question gives where it comes from, why it is still open, how it
fits this format, how our benchmark can test it, and a rough effort. Ranked by fit times testability. These are
hypotheses until a round tests them.

## The closest prior work: book replay is not new

The single most important finding is a project, not a paper. itchpress ([GitHub, MIT licence](https://github.com/ArkaKhorchidian/itchpress))
compresses a whole Nasdaq TotalView-ITCH 5.0 day losslessly by having encoder and decoder replay an identical order book
and store only what the book fails to predict. It names the order an execution, cancel, delete or replace acts on by the
stock's recency rank and then the order's rank among that stock's live orders, newest first, which is the same idea as
this format's per-order codec. It codes its column streams with an adaptive binary range coder and an order-2 context coder,
keeping whichever is smallest per stream. On the 30 December 2019 sample it reports about 4.8 bytes a message for the
whole day (6.42 times smaller than raw, 53% smaller than zstd -19 --long), with timestamps the largest share of the output
at about 44%. It also reports decompression at about 51 MB/s of raw ITCH, roughly ten times slower than zstd, and puts that
down to the order-book replay being sequential and bound by memory latency when millions of orders are live. Its README
does not give a first-commit date, so which work came first cannot be told from it.

Consequences for the paper: the per-order codec cannot be presented as the first to name orders by recency rank. What this
format can still claim is narrower and must be checked against itchpress directly: a per-stock DataFrame layout readable
from pandas and Polars, decoding at tens of nanoseconds an event rather than hundreds, price-level books as well as
per-order ones, a published benchmark with steadiness and memory, and machine-checked bounds.

## Ranked open questions

### 1. Decoding state-dependent streams in parallel (high fit, testable, medium-high effort)

Encodings whose decoding depends on earlier values are the known weak spot of fast formats. The columnar-format study of
[Zeng 2023](https://doi.org/10.14778/3626292.3626298) lists encodings with sequential dependencies as hard to parallelize
(its GPU lesson), FastLanes removes the dependency of delta decoding by transposing values into an interleaved layout
([Afroozeh 2023](https://doi.org/10.14778/3598581.3598587); [Afroozeh 2025](https://doi.org/10.14778/3749646.3749718)),
and Pcodec decodes the batches inside a page one after another while letting pages decode in any order
([Loncaric 2025](https://doi.org/10.48550/arXiv.2502.06112)). A book replay is not a prefix sum, so the transposition
trick does not apply, and itchpress names the replay as its speed limit. Recoil shows a related move for entropy coding:
one rANS bitstream can be decoded from many points at once if the encoder stores a little intermediate state as metadata
([Lin 2023](https://doi.org/10.1145/3605573.3605588) (not read in full)).

Attack: store a compact checkpoint of the live book (the live-order set and per-side last prices) every K events, so K-event
segments can be replayed on separate cores and a reader can start mid-file. Measure bits added per event against decode
speed-up on 2 cores and random-access latency, for K from 2^14 to 2^20, on QQQ and a multi-stock day.

**Measured (round 80, results/r80_checkpoint_spacing.txt).** A checkpoint costs 34-35 bits per live order on both QQQ and AA,
about the cost of one event, so with QQQ's ~6,600 live orders a checkpoint every 2^14 events adds 44% to the file and every 2^20
adds 0.7%. Random access costs the whole segment's stream decode plus half its replay, linear in K (about 1.2 ms median at 2^16 on
QQQ). Two cores read the whole file 1.7-1.9x faster with one checkpoint or two hundred, so for whole-file reads more checkpoints buy
nothing. The finding that was not obvious: on QQQ 92-95% of live orders outlive 2^14-2^16 events, so a checkpoint stored as a delta
against an earlier full one costs 6-9% of a full one. Full checkpoints every 2^20 with deltas every 2^16 cost 0.62 bits/event,
5.5x less than full checkpoints at the same access latency, or about 5x faster random access at the same size. AA's thin book
churns and gains only ~1.6x. The optimum follows the square-root law (cost 2*sqrt(lambda*c*S)), so shrinking the state S is the
lever. Still open: survival on a whole-market day, and a proved bound on delta size; the design moves to question 6.

### 2. Replay at full-market scale (high fit, testable, medium effort)

itchpress's slow decode comes from millions of live orders across all stocks. This format has only been timed per stock.
Attack: encode and decode every book event of a whole ITCH day (all 8,695 stocks), measure ns per event, page faults and
cache misses as the live set grows, and try cache-aware layouts (per-stock slot pools, prefetching the referenced order).
This folds into the planned size-scaling round.

**Measured (results/r84b_market_scale.txt, one pass over all 363M book events of the ITCH day).** Live orders across the whole
market peak at 1.74 million, while the largest single book (AAPL) peaks at 42,774 and the median stock at 114, so per-stock
replay works on a set about 41 times smaller than an interleaved whole-market replay. Survival between checkpoints follows book
depth, not activity: books under 512 live orders keep 58-65% across 2^14 of their own events, books over 4,096 keep 95-97%, and
busy ETFs such as IWM churn at about 50%. Weighted by checkpoint bytes, delta checkpoints cost 11.8% of full ones at 2^14 and
13.2% at 2^16 over the 2,038 stocks with enough events. Recency is near universal: 96.0% of referencing events name one of the
stock's 64 newest live orders (median rank 6). Still open: replay speed and cache behaviour at this scale (no timing was run).

### 3. Static fast coders against adaptive context coders on book residuals (high fit, testable, medium effort)

Pcodec, FastLanes and this format use static per-chunk codes so that decoding is fast; itchpress uses adaptive context
mixing and is smaller but about ten times slower than zstd. Where the size-speed frontier lies for order-book residuals is
unmeasured. Attack: run itchpress on the dev ITCH day restricted to the 11 dev stocks (its input must be ITCH BinaryFILE),
compare bytes per event on the fields both store and decode time; then try one cheap context (previous message type, or the
side) on our two largest streams to see how much of the gap a static coder can close.

**Measured for sizes (results/r91_size_coding.txt, the two development price-level hours, sizes only).** Sizes are 56% of the
Coinbase file (16.6 bits each; 23% are fresh values at 33.5 bits) and 39% of the Bybit file (7.2 bits each). Adaptive models
reset every block (level history, a model of cancels of recently added orders, transitions, value frequency, mixed with today's
code) save 9.3% (Coinbase) and 13.9% (Bybit) of size bits, about 5% of either file; most of it comes from sizes coming back
(38-39% equal one of the level's last three distinct sizes). A static two-pass version that fits today's per-block tables (two
size tables chosen by whether the level exists, plus a "second size before" kind) saves 2.3% and 4.8% of size bits, 1.3-1.9% of
the file, for a few extra operations per size; the adaptive coder would cost 50-300 operations per size against 5-10 today, so it
suits only an optional archive profile.

**Measured for every price-level stream (results/r94_levels_floor.txt, the eight development hours, bits only).** After sizes,
prices are the remaining bits: 29-51% of the file (about 10.8 bits a row on Coinbase BTC, more than its sizes). A book-aware
model that codes the next level by its rank, gap and age in the replayed book saves 12-25% of price bits, 3.7-12.4% of the
file (Coinbase BTC -24%, Bybit BTC -22%, ETH -12 to -15%), decodes exactly, and loses nothing by resetting the book every
block. Times, the nanosecond remainder and row counts are already at their floor. Together with sizes, adaptive coding would
save 9.5% of the file on Coinbase ETH and 14.5% on Bybit BTC; static per-block tables about 1.6% and 4.1%. A static per-block
rank code for prices would save about 10% of price bits on sparse books but loses on dense ones, and makes the reader replay the
book; six price tables split by row position and whether the previous row was a removal save 2-3% of price bits on Bybit.

**Tested with a real coder (results/r95_archive_profile.txt).** A C adaptive binary range coder for prices (the book walk) and
sizes, decoding all eight development hours exactly block by block, makes files 7.4-11.4% smaller on Bybit and 8.7-17.3% on
Coinbase, close to the idealised estimates (prices within 0.8%; sizes within 0.7% on Coinbase ETH, 8.3% above on Bybit BTC),
but decodes at 250-670 ns a row against 6.7-9.4 for today's reader: 26-99 times slower. Mixing models adds only 0.2-0.6% for
twice the time. Decision for now: no archive profile; the static per-block versions of the same contexts are the practical path.

**Static context tables, measured in real bytes (results/r97_static_contexts.txt).** Keeping per-block Huffman tables but
switching them by cheap context saves 2.55% of all development files (Bybit 3.3-4.0%, Coinbase 1.4-1.9%), table descriptions
included (they cost 0.7-1.0% of the file, so they are not free): sizes split by whether the level exists or came back after a
removal, its price bin and side, plus a "second size before" kind; non-first prices by row position and rows left; first prices
by side and side count; counts by the other side's and the previous message's count. The Huffman decode is unchanged; the reader
does about 10-20 more operations a row. A decoder rebuilt every symbol exactly. The study also found that today's block reader
does not reject unknown flag bits, so any new block kind needs a new block marker or a reader that checks flags.

### 4. The entropy floor of timestamps (high fit, testable, low-medium effort)

Timestamps are the largest part of both formats' output (about 44% in itchpress; 21.4 of 32.7 bits an event on QQQ here,
with the low 12 bits of longer gaps measured as incompressible noise). Whether cross-stock bursts or message-type context can
predict them is open. Attack: estimate conditional entropies of the timestamp gap under several explicit models
(previous gap, message type, same-stock vs other-stock activity in a whole-day file) and connect the best one to the Lean
entropy bound, so the paper can say how close the timestamp stream is to the floor under each model.

Status (round 66, dev data): measured. Under adaptive models that include their learning cost (iid bins, previous gap,
event type and previous type, two previous gaps, and an online mix of five), the best model codes QQQ gaps in 20.04 bits an
event and AA in 20.84, against 20.43 and 21.29 in obf 0.27.0 and 20.23 (QQQ) in itchpress. The raw low bits are uniform.
So obf sits within 0.39-0.45 bits of every model tested; on a small stock (A, 87k events) the richer models lose to their
own learning cost. Cross-stock context in a whole-day file is still untested. See results/r66_timestamp_floor.txt.

**Measured again (results/r92_timestamps.txt, all 363M events of the development ITCH day, bits only).** The single-stock floor
holds at about 20.0 bits an event on QQQ (own-history models: QQQ 20.09, AA 20.99, A 22.99). Other information barely helps:
the whole market's last event saves at most 0.05 bits on QQQ; related listings (GOOG and GOOGL) 0.01 bits or less; ETF pairs
cluster within 10 microseconds 4-10 times more often than chance, but that is worth only 0.01-0.07 bits for QQQ (0.31 for TQQQ
given QQQ), less than a cross-stock code's own overhead; and order lifetimes as context save 0.00-0.02 bits. Below 1
microsecond, the bits of gaps of 10 microseconds or more are uniform. Conclusion: a multi-stock container would save under 0.25%
on QQQ and a lifetime-conditioned timestamp kind nothing; the timestamp cost is close to irreducible.

### 5. Choosing encodings for serially correlated blocks by exact cost (medium fit, testable, low effort)

BtrBlocks picks schemes from a sample of ten 64-value runs, excludes date and timestamp columns from its evaluation, and has
no delta scheme ([Kuschewski 2023](https://doi.org/10.1145/3589263)); Pcodec chooses its delta mode from samples of about
100 consecutive values ([Loncaric 2025](https://doi.org/10.48550/arXiv.2502.06112)); LeCo shows serial correlation is
under-used, treats optimal partitioning as NP-hard and falls back to heuristics ([Liu 2024](https://doi.org/10.1145/3639320)).
Attack: for each block, compute the exact coded size of every candidate (the bin code makes this cheap) instead of
sampling, and measure the gain over sampling and over the current fixed rules on the price-level hours.

**Measured (results/r86_encoding_choice.txt, the eight development price-level hours, sizes only).** The sampled choice loses
nothing: running the same rule with full encodes of every block gives byte-for-byte the same files, and the step estimate picked
the smaller option in all 96 decisions. Choosing every option per block by exact size saves 1.68% overall, almost all of it on
Coinbase BTC (5.6-6.0%), from two deliberate read-speed trades: the 3% bar on the slot kinds (0.76%) and price references being
off by default (the rest). Block length hardly matters (5-minute blocks 0.35% larger, 20-60-minute blocks 0.14-0.18% smaller).
Worth a small engineering change: let each block also try references, keeping each slower feature only if it saves 3%
(-5.3% and -5.6% on the Coinbase BTC hours, no change elsewhere, -1.54% overall).

### 6. Benchmarks that measure whole pipelines, memory and steadiness (fit as a contribution, low effort)

The largest time-series compression study to date asks for benchmarks of complete pipelines rather than components and
leaves memory use and random access to future work ([Matt 2025](https://doi.org/10.48550/arXiv.2510.07015)); Pcodec's own
evaluation caps large datasets at 2 million rows ([Loncaric 2025](https://doi.org/10.48550/arXiv.2502.06112)). This
benchmark already measures whole files, write time, memory, cold reads and p95; adding random access and the out-of-sample
sets would make it a contribution in its own right.

**Measured (results/r87_random_access.txt, five ITCH stocks from 276 to 37,800 live orders; sizes, work counts and
correctness, no timing).** Chained delta checkpoints beat both full checkpoints and the two-level scheme at every depth: each
delta costs 2.4-7% of a full checkpoint on QQQ and 1-7.6% on AAPL, but 38-74% on thin books, and the two-level scheme came out
at 0.99-1.32 bits/event on QQQ, not the 0.62 estimated from survival alone. Cutting the per-order streams into pages every 2^14
events on a 2^18-event grid is free (-0.13 to +0.03 bits/event) plus 0.02-0.04 for a seek and time table. A default rule (pages
every 2^14; a checkpoint every 2^15 events below 1k live orders, 2^16 below 16k, else 2^17; a full checkpoint every 32
checkpoints) adds 0.7-1.0% to the file (2.8% on AAPL) and cuts the 95th-percentile access work 2-14x against full checkpoints
of the same size. Every delta, replay and time seek was verified exact. Next: an engineering change (paged streams and seek table
first, then chained checkpoints) with access latency timed.

### 7. Faster entropy decoding of our own streams (low-medium fit, testable, medium effort)

Interleaving several ANS or Huffman decoders hides the dependency between consecutive symbols and lets SIMD work
([Giesen 2014](https://doi.org/10.48550/arXiv.1402.3392) (not read in full)). Our Huffman streams decode one symbol at a
time. This is known engineering rather than a research gap, and only matters for layout version 1 now that version 2 hands
streams to Pcodec, which already interleaves its tANS decoders ([Loncaric 2025](https://doi.org/10.48550/arXiv.2502.06112)).

### 8. A snapshot layout: whole snapshots stored as changes (found by measurement, testable, low-medium effort)

Measured on the development hours (results/r82_aggregation.txt): on whole snapshots of the full book, the level layout's lead over
Parquet falls from about 2x to 1.2-1.4x, because zstd finds the deep levels that repeat from one snapshot to the next while the
level layout codes every level of every snapshot on its own. Storing each snapshot as its changes from the one before costs 3.1x
less on Coinbase full depth every second (0.83 MB instead of 2.57 MB an hour), but on shallow windows (top 10, top 50) the changes
are larger than the snapshots, because every move of the best price shifts the whole window. Attack: a snapshot layout that
returns whole snapshots but stores, per block, whichever is smaller: the snapshot or its changes, with the window shift coded as a
single offset rather than as removals and additions. Prior art to check: delta coding of successive snapshots in time-series
databases and in video coding (key frames and predicted frames).

**Measured (results/r84a_snapshot_layout.txt, sizes only).** Choosing per block between whole snapshots and changes, with the
first message of a changes block a full key frame, gives 3.07x on Coinbase full depth every second (2,571 to 838 KB an hour,
3.7x below Parquet's whole snapshots) and 1.92x every 5 s, 6.4% at top 50 every second, and nothing at top 10, where every level's
size changes within a second and sizes are most of the file. Coding the window shift as one offset cuts rows but only 2.5-3.3% of
bytes; remembering levels that left the window gains 0-1.4%. A production version needs a changes-block kind (flag bit 17 is
free), the window depth in the file description and a small shift stream.

## Also noted

The columnar-format study also argues for simple encodings, because choosing among many schemes at decode time costs branch
mispredictions, and for lightweight encodings over block compression on fast storage
([Zeng 2023](https://doi.org/10.14778/3626292.3626298)). Both bear on this format's several size kinds per row and should be
checked with a branch-miss count on the price-level decoder.

Coverage: the papers were read as automatic summaries of their full text rather than the text itself, so check an exact
number against the paper before reusing it; itchpress was read from its README only, and its numbers are as reported there.
Recoil's evaluation and conclusion pages and Giesen's paper were not read in full. Preprints from the last few weeks may be
missing; arXiv was not searched directly.
