# Round 80 hypotheses (written before measuring)

Setting: per-order layout, n events, a book checkpoint every K events (state = live orders + stream positions + sums).
Literature: Young/Daly-style checkpoint intervals give T* = sqrt(2C/lambda); Recoil (Lin et al., ICPP 2023) stores decoder states
at split points so one rANS stream decodes from many places; ReplaySSM derives a sqrt law for its replay window.

Model. Let S be the bits of one checkpoint (about b bits per live order times L live orders, plus a fixed part F), and let t be the
cost of replaying one event (t_r) plus decoding its stream values (t_s).
- Size added per event: (L*b + F)/K, plus, if the streams are cut at checkpoints so a reader can start there, h/K for the per-segment
  overhead of the 16 stream coders (headers, tables).
- Random access to a uniformly chosen event: about K/2 * (t_r + t_s) plus the time to load one checkpoint (~ L * t_load).
- Minimising added bits + lambda * access time gives K* = sqrt(2 (L*b + F + h) / (lambda (t_r + t_s))): the square-root law.

H1: added bits per event fall as 1/K with slope L*b + F, with L the mean live set at the checkpoints (a few thousand on QQQ).
H2: access latency grows linearly in K with slope ~ (t_r + t_s)/2 per event, plus a constant ~ L * t_load.
H3: the non-obvious multiplier: random access needs the streams cut at checkpoints too, so h (per-segment stream overhead) and not
    only the book state sets K*; for Pcodec h is hundreds of bytes per segment across 16 streams, which may exceed the book state.
H4: on p cores, a full read speeds up by min(p, n/K) minus the checkpoint load cost, so K <= n/p costs nothing extra in time.
