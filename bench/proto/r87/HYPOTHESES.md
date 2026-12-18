# Round 87: a random-access index for the per-order (ITCH) layout. Hypotheses written before measuring.

Prior work checked (briefly):
- Sampled indexes over compressed sequences (delta-coded bitmaps with an absolute sample every s values, access in O(s)
  plus a search over the samples): the classical space/time knob is the sampling step; the cost per sample is fixed.
- Video coding: I-frames (key frames) are large, P-frames are coded against an earlier frame; a P-frame coded against the
  GOP's I-frame rather than its neighbour can itself be a random access point (access = I + one P), at some loss of
  compression against a P chain. Longer GOPs compress better and seek slower.
- Recoil (Lin et al., ICPP 2023): store intermediate decoder states plus symbol indices as metadata at split points;
  splits can be dropped later to trade parallelism for size. Our "state" is the live book, far bigger than a rANS state.
- Time-series stores (Prometheus index, Parquet page/column index, ClickHouse marks): per-block min/max time and byte
  offsets, so a seek by time is a binary search over a small table, then a decode of one block.
None treats a decoder state that is a slowly changing set (the live orders) and can itself be delta-coded.

H1 (two-level wins on deep books). Full checkpoints every K1 with deltas every K against the last full one cost, on QQQ at
   K=2^16, K1=2^20, at most ~0.7 bits/event (round 80 predicted 0.62 with a survivor bitmap); coding the removed orders as gaps
   rather than a bitmap makes deltas on deep books cheaper than round 80's 6-9% of a full checkpoint.
H2 (chains are smaller but slower). Chained deltas (each against the previous checkpoint) cost less than two-level deltas,
   since neighbours K apart share more orders, but access decodes a chain of on average K1/(2K) deltas; at equal size the
   two-level design needs less checkpoint work per access. On thin books (AA, IWM: a few hundred live orders, ~50% survival)
   deltas save under 2x and full checkpoints alone are already small.
H3 (stream cuts as pages are nearly free). Cutting each of the 16 Pcodec streams into pages of one chunk at the checkpoint
   grid (exact page sizes) costs well under round 80's separate-chunk overhead (0.65 bits/event at 2^14), e.g. < 0.2 bits/event at
   2^14 including the page table; pages finer than K (P < K) make stream decode work track the replay length instead of K.
H4 (time index is almost free). A seek table holding each boundary's timestamp and stream positions, delta-coded, costs
   < 0.05 bits/event at K = 2^14, and the type+gap streams alone map a time to an exact event number inside a segment.
H5 (rule by depth). The best default depends on live-order depth L, not on events: deep books (L >= ~1k) want two-level
   (full every ~2^20, deltas every ~2^16 or finer); thin books (L < ~512) want full checkpoints only, at a K that keeps the
   added bits under ~1% of the file (~0.3 bits/event).
