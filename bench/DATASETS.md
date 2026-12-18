# Benchmark datasets

## Held-out hours of the owner's own recordings (D1 to D3)

**Rule, fixed on 18 Dec 2026 before any measurement:** use 10 Dec 2026 (UTC), a day none of the development files came from, at hours 09 and 21. Where an hour is over 10 MB compressed, take the next later hour that is not. That size cap comes from the Google Drive connector this workspace uses, which refuses downloads over 10 MB.

| File | Feed | Symbol | Hour (UTC) | Size as recorded | Lines |
|---|---|---|---|---|---|
| cb_BTC_09.zst | Coinbase level2_batch | BTC-USD | 10 Dec 09h | 8,623,731 | 63,718 |
| cb_BTC_21.zst | Coinbase level2_batch | BTC-USD | 10 Dec 21h | 9,069,762 | 63,203 |
| cb_ETH_09.zst | Coinbase level2_batch | ETH-USD | 10 Dec 09h | 7,798,836 | 62,330 |
| cb_ETH_21.zst | Coinbase level2_batch | ETH-USD | 10 Dec 21h | 8,635,108 | 62,641 |
| by_BTC_09.zst | Bybit orderbook.50 | BTCUSDT | 10 Dec 09h | 10,084,718 | 167,163 |
| by_BTC_21.zst | Bybit orderbook.50 | BTCUSDT | 10 Dec 21h | 8,713,946 | 150,994 |
| by_ETH_10.zst | Bybit orderbook.50 | ETHUSDT | 10 Dec 10h (09h was 11.0 MB) | 8,547,676 | 160,635 |
| by_ETH_21.zst | Bybit orderbook.50 | ETHUSDT | 10 Dec 21h | 10,174,290 | 161,365 |
| kr_SOL_09.zst | Kraken level3 | SOL/USD | 10 Dec 09h | 7,637,252 | 216,216 |
| kr_SOL_21.zst | Kraken level3 | SOL/USD | 10 Dec 21h | 7,386,836 | 209,905 |

All sizes match the sizes Drive reports, and each file's first line was checked for its feed, symbol and start time.

### Development files (excluded)

These were used while the codec was being built:

- **Coinbase:** BTC-USD on 22 Nov (all hours), BTC-USD on 26 Nov 18h, and ETH-USD on 12 and 13 Dec 03h.
- **Bybit:** ETHUSDT on 11 Dec 23h, 12 Dec 06h, 13 Dec 02h, 16 Dec 04h and 17 Dec 04h, and BTCUSDT on 13 and 14 Dec 03h.
- **Kraken:** SOL/USD on 12 Dec 04h and 05h, 14 Dec 04h and 16 Dec 04h.

### Known biases

- **Quieter hours only.** Because of the 10 MB cap, the held-out set has no hour from the busy US session (13h to 16h UTC is 12 to 19 MB an hour on every feed), so it leans towards quieter hours. To fix this, busy hours can be supplied by another route (for example attached directly to the chat).
- **No held-out Kraken BTC or ETH.** Every Kraken BTC/USD and ETH/USD hour on that day is 33 to 60 MB, so none could be downloaded, and the held-out Kraken data is SOL/USD only.

## Public datasets

- **P1:** the Nasdaq TotalView-ITCH 5.0 sample days published at emi.nasdaq.com/ITCH (about 4.7 to 5.6 GB gzip per day; checked reachable on 18 Dec). Symbol rule: the most active symbol, then one symbol per volume decile, the first in sorted order within that decile.
- **P2:** vendor free samples, only if their terms allow benchmark use (not yet checked).

### P1 as used (fixed by the rule above, 18 Dec 2026)
Nasdaq TotalView-ITCH 5.0, 30 Jan 2019 (01302019.NASDAQ_ITCH50.gz, 4,764,426,091 bytes, the size the server lists; the published
md5 file could not be fetched, but the file decompressed without a gzip error: 368,366,634 messages, 363,118,215 book messages
(add, executed, cancel, delete, replace) over 8,695 stocks). Chosen stocks and their book messages: QQQ 3,448,973 (most
active), then one per decile of activity, first by name: AA 394,502; A 86,743; AAN 40,708; ABR 17,216; AAON 9,583; AAAU 5,814;
ABDC 1,259; AAME 751; AAMC 324; ABR-A 106. Extracted with bench/itch/itch.c into one event file per stock.
