# Round 92: is ~20 bits/event really the timestamp floor? (Nasdaq ITCH 5.0, 30 Jan 2019, DEV day only)

Written before measuring. Bits and correctness only; no timings (another agent owns the machine's clock).

## Related work (brief search)
- Order flow is well described by mutually exciting (Hawkes) point processes, within one book (Toke; Bacry, Mastromatteo and Muzy 2015
  review; Jain et al. 2023, arXiv 2312.08927) and across assets; cross-excitation between events is real but can be inhibitory, and
  intensities are strongly state-dependent (Morariu-Patrichi and Pakkanen, arXiv 1809.08060). These are models of *rates*, at ms to s
  scales; none reports the code length of exact ns timestamps.
- Order lifetimes are heavy-tailed (power laws, Challet and Stinchcombe 2001; q-exponential cancellation times on LOBSTER/Nasdaq data,
  arXiv 2306.00093). SEC Data Highlight 2013-04: cancellations of large stocks cluster at 2, 2.5, 3, 4 and 5 ms (timer artefacts).
- Time-series compressors (Gorilla delta-of-delta, Pcodec binning, arXiv 2502.06112) code each series alone; Pcodec's binning is near the
  iid entropy, which r66 already reproduced. Nothing found that codes one instrument's timestamps given another's.

## Coding frame
Everything is an adaptive (sequential KT) code length, so learning cost is included. A gap or residual is coded as a quarter-octave bin
(modelled) plus raw low bits at 1 bit each, as in r66. "X given R" = X's timestamps when the decoder already has every event of the set R
(the rest of a multi-stock file): code k = number of R events since X's previous event (log-binned, modelled), then the residual from the
last R event (or from X's previous event when k = 0). Saving = cost(X alone) - cost(X | R), which equals the mutual information a joint
file could exploit.

## Hypotheses
H1 (reproduce). Own-history best single context reproduces r66 within 0.05 bits/event (QQQ 20.09, AA ~21.0, A ~23.0).
H2 (whole market). Given the whole market, the residual from the last market event is small (median < 5 us), but coding k costs ~6-8 bits,
   so X | market saves at most 1 bit/event on QQQ (net under 5%). Cross-stock dependence at ns scale is mostly noise.
H3 (related set). Related sets help more per event of context than the market: GOOG | GOOGL and QQQ | (TQQQ, SQQQ, top constituents)
   save 1-3 bits/event, driven by events sharing a timestamp or falling within 1 us of a related stock's event (one aggressor sweeping
   several books, ETF arbitrage). Share of X events within 1 us of a related event: 10-30% for GOOG/GOOGL, under 10% for QQQ.
H4 (low bits). Below 1 us the gap's bits are uniform: H(gap mod 1000 | gap >= 10 us) >= 9.9 of 9.97 bits, mod 100 >= 6.6 of 6.64, mod 10
   >= 3.3 of 3.32, for own gaps. Residuals to a related event under 1 us are NOT uniform (a matching-engine latency peak), with entropy
   under 8 bits for r < 1000 ns.
H5 (same instant). Exact ties are rare within one stock (QQQ 1%) but executions from one aggressive order share a timestamp: the tie share
   is > 30% among E/C events. Ties across stocks within the market are > 5% of QQQ events.
H6 (lifetime). For cancels/executions/replaces the age of the referenced order at the previous event (ts[i-1] - add_ts) is informative:
   conditioning the gap bin on (type, age bin) saves 0.3-1.0 bits per reference event over (type) alone. Coding the lifetime directly is
   worse than the gap (lifetime >= gap). Lifetimes in 1-10 ms cluster at round ms values (SEC), visible as H(lifetime us within ms) below
   log2(1000), but the ns low bits of lifetimes stay uniform.
H7 (floor). With all of the above the plausible floor for QQQ is 17-19 bits/event; the ns low bits (~13-14 bits) remain incompressible.
