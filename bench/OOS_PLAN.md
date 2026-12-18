# Development and out-of-sample (OOS) plan

Written 18 December 2026, 10:20 UTC, before any of the OOS files below were downloaded or looked at.
Purpose: the format and its settings were developed on a small set of days, so results on those days may flatter it.
Every dataset is now labelled dev (used for design decisions) or OOS (touched once, at the end, with frozen code).

## Honest status of the data used so far

| Data | Role | Why |
|---|---|---|
| Own recordings, 22 and 26 Nov, 11 to 17 Dec 2026 | dev | used to build the codec |
| Own recordings, 10 Dec 2026 (09h and 21h) | dev from now on | chosen as held out on 17 Dec, but its results were then looked at many times while the format changed (unit step, header, writer) |
| Nasdaq ITCH, 30 Jan 2019, 11 stocks | dev | several decisions were made after seeing it (compressed header, parallel threshold, pdep, layout v2) |

## Out-of-sample sets (chosen by rule, before looking)

1. **Nasdaq-family ITCH, other days and venues.** Every ITCH 5.0 file listed under emi.nasdaq.com/ITCH/ (Nasdaq PSX ITCH and Nasdaq BX ITCH folders) other than the dev day. Per file: the most active stock and one stock from each tenth of the activity range, first by name (the same rule as the dev day). OOS by period (other dates) and by venue (PSX, BX).
2. **IEX DEEP (price levels, US equities).** The first trading day of each calendar quarter of 2026 that is still in IEX's trailing twelve-month HIST window. Symbols by the same activity rule, plus SPY.
3. **Tardis free first-of-month samples (crypto).** incremental_book_L2 for 2026-03-01, 2026-06-01, 2026-09-01 and 2026-12-01, for: binance-futures BTCUSDT, bitstamp BTCUSD, coinbase BTC-USD and deribit BTC-PERPETUAL (whichever of these have a free sample; a missing one is reported as missing, not replaced). 2025-12-01 for the same symbols is dev, to build the converters.
4. **Own recordings after the code freeze.** Hours 09 and 21 UTC of every day from 19 December 2026 that the user uploads; these did not exist when any design decision was made.

## Protocol

- Before the first OOS run: freeze the package version and the benchmark scripts, and record the SHA-256 of every file in lobpack/ and bench/ in `results/OOS_FREEZE.json`.
- Each OOS dataset is run once with the frozen code, all formats, the same metrics as dev (size, hot and cold read, p95 and CV, write time, memory, exactness). Every result is reported, wins and losses.
- Any code change after an OOS run is post hoc: its numbers are reported separately and labelled as such, and the frozen OOS numbers stay in the paper.
- Converters for new sources (IEX pcap, Tardis CSV) may be built on dev files only.
- If a source cannot be downloaded from this environment, the user may fetch it; the file list stays as chosen above.
