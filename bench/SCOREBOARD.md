# Scoreboard

Updated every round. Development data only (see OOS_PLAN.md); single thread; lobpack version shown per row.
"Best rival" is the best of Pcodec, Arrow, Parquet, Vortex, DuckDB, Aura and itchpress on that measure. ✓ = lobpack is best.

## Price levels (Coinbase ETH 09h / Bybit BTC 09h unless noted)

| Measure | lobpack | Best rival | Status | Source |
| --- | --- | --- | --- | --- |
| Size, 8 hours (bits/row) | 13.4-21.6 (0.26) | Aura 13.0-22.5: Aura smaller on Bybit by 1.3-3.4%, lobpack smaller on Coinbase by 4-7% | split | results/r61_aura_levels.json |
| Hot read (ns/row), round-robin | 8.17 / 9.89 (0.27.3) | Pcodec 8.68 / 10.64; Arrow 7.28 / 8.37 | ahead of Pcodec, 11-15% behind Arrow | results/timing_R1_20261218T151610.json |
| Cold read, 100 MB/s (ns/row) | 36.4 (0.26) | Pcodec 44.4 | ✓ | results/cold_cb_ETH_09_100_* (latest) |
| Cold read, local disk (ns/row) | 14.5 (0.26) | Arrow 13.8 | level | results/cold_cb_ETH_09_disk_* (latest) |
| Write (s, one hour), 1 thread | 0.48 / 0.55 (0.27.9); 2 threads 0.29 / 0.36 | Arrow 0.04 / 0.05; Aura 0.30 / 0.34; Pcodec 0.48 / 0.46 | level with Pcodec on Coinbase, behind on Bybit; level with Aura on two threads | results/W_20261218T1821*.json |
| Peak memory, write / read (MB), 1 thread | 43/71 cb, 82/118 by (0.27.9); 2 threads write 119 / 152 | Pcodec 17/70, 22/94 | behind on write (was 89 / 148 before round 81) | results/W_20261218T1821*.json, r81_write_memory.txt |

## Individual orders (Nasdaq ITCH 30 Jan 2019, QQQ / AA)

| Measure | lobpack | Best rival | Status | Source |
| --- | --- | --- | --- | --- |
| Size (bits/event) | 31.06 / 32.31 | itchpress 30.51 / 31.89 (same fields) | itchpress 1-3% smaller on the busiest stocks | results/r60_itchpress_*.json |
| Hot read (ns/event), round-robin, 1 thread | 32.6 / 30.7 (0.27.3) | Arrow 13.3 / 13.5; Pcodec 24.7 / 19.9 | behind | results/timing_R1_20261218T151633.json |
| Hot read QQQ, 2 threads (ns/event) | 23.7 (0.27.0, checkpoint) | Pcodec 13.1 | behind | round 65 |
| Cold read, 100 MB/s (ns/event) | 90.7 | Pcodec 91.3 | level | cold_itch_6449_100_* (latest) |
| Timestamp gaps (bits/event) | 20.43 / 21.29 | itchpress 20.23 (QQQ); best model tested 20.04 / 20.84 | within 0.45 bits of every model | results/r66_timestamp_floor.txt |
| Write (s), QQQ / AA | 1 thread 0.67 / 0.059; 2 threads 0.53 / 0.058 (0.27.3) | Parquet 0.67 / 0.09; Arrow 0.11 / 0.012 | ahead of Parquet, behind Arrow | results/W_20261218T1501*.json |
| Small price-level file read, 100 messages (us) | lobpack.read 76 / 55; two tables 36 / 22 (0.27.4) | Aura 95 / 64 | ✓ | results/r75_small_reads.txt |
| Small file read (106 events) | 68-77 us (0.26.3) | Aura about 80 us | ✓ (narrowly) | round 64 |

## Next targets, in order
0. Rounds 73-74: splitting the price symbols by context makes Bybit files 0.6-1.3% smaller but reads 0.5-1 ns a row slower; dropped.
0. Round 71: streaming stores for the output were 1 ns a row slower here (huge last-level cache); untested on machines with small caches.
1. Price-level hot read: 0.26.2 reads slot blocks in two passes (round 63); round-robin timing shows lobpack level with or ahead of Pcodec. The earlier "20% behind" came from timing formats back to back.
2. Small-file fixed cost: done in 0.26.3 (one C call); the rest is the Python layer and the file description.
3. Write time for price levels: 0.27.1 skips the losing encode where a 10% prefix decides (22-29% faster, same bytes). Two-thread write memory (181-247 MB) is malloc heaps kept per thread; returning tables to the system cost 8-28% write speed (round 68, reverted). Coinbase BTC still runs both encodes. The read-back check is 4-7% of write time and stays.
4. Per-order replay: 0.27.1 picks among the two newest bitmap words without a branch. About half the remaining mispredicts are the event-type dispatch itself, which carries the type's entropy.
