"""Round 92, part 4: a code that can use microsecond lead-lag. X's next event time is coded as a walk over the intervals between the
events of R (fully known to the decoder): for each interval since X's previous event, a binary flag 'X's event falls in this interval'
(context: octave of the interval length, octave of time elapsed since X's previous event, whether the interval starts at an R event,
X's event type), then the offset inside the chosen interval (bounded by its length; context: octave of length, R-start, type).
Control: the same code with R shifted by a uniform 1-10 ms (same rates, alignment broken) isolates the scheme's own overhead."""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r66'); sys.path.insert(0, '/home/claude/bench/proto/r92'); import numpy as np
from ts_models import bins, adaptive
from an import REC, TYPES
rng = np.random.default_rng(920)
def oc(v, cap=47): b, _ = bins(np.maximum(v, 0).astype(np.uint64)); return np.minimum(b // 4, cap).astype(np.int64)
def load(s):
    r = np.fromfile(f'/home/claude/bench/proto/r92/out/{s}.xs', REC); tm = np.zeros(256, np.int64); tm[np.frombuffer(TYPES, 'u1')] = np.arange(7)
    return r['ts'].astype(np.int64), tm[r['type']]
def walk(x, ty, y):
    n = len(x); y = np.r_[np.sort(y), np.int64(2**62)]
    # R events strictly inside each X gap (x[i-1], x[i]); ties (none across stocks in practice) count as after x[i]
    lo = np.searchsorted(y, np.r_[x[0], x[:-1]], 'right'); hi = np.searchsorted(y, x, 'left'); k = np.maximum(hi - lo, 0)
    # flag-0 entries: interval from x[i-1] to first R (if k>0) and from each inner R event to the next R event
    gi = np.repeat(np.arange(n), k); m = np.arange(len(gi)) - np.repeat(np.cumsum(k) - k, k) + np.repeat(lo, k)   # index of inner R events
    xp = np.r_[x[0], x[:-1]]
    f0_start = np.r_[xp[k > 0], y[m]]; f0_len = np.r_[y[lo[k > 0]] - xp[k > 0], y[m + 1] - y[m]]
    f0_el = np.r_[np.zeros((k > 0).sum(), np.int64), y[m] - xp[gi]]; f0_R = np.r_[np.zeros((k > 0).sum(), np.int64), np.ones(len(m), np.int64)]
    f0_ty = np.r_[ty[k > 0], ty[gi]]
    # flag-1 entry per X event: interval that contains x[i]
    s = np.where(k > 0, y[np.maximum(hi - 1, 0)], xp); L1 = y[hi] - s; el1 = s - xp; R1 = (k > 0).astype(np.int64)
    st = np.r_[f0_start, s]; fl = np.r_[np.zeros(len(f0_start), np.int64), np.ones(n, np.int64)]
    ctx = ((np.r_[oc(f0_len), oc(L1)] * 48 + np.r_[oc(f0_el), oc(el1)]) * 2 + np.r_[f0_R, R1]) * 7 + np.r_[f0_ty, ty]
    o = np.argsort(st, kind='stable')
    cflag = adaptive(fl[o], ctx[o], A=2)
    res = x - s; b, raw = bins(res.astype(np.uint64)); cres = adaptive(b, (oc(L1) * 2 + R1) * 7 + ty) + float(raw.sum())
    return cflag, cres, np.mean(k > 0)
out = []
for X, Ys in [('QQQ', ['SPY']), ('QQQ', ['TQQQ']), ('QQQ', ['SPY', 'TQQQ', 'AAPL']), ('SPY', ['QQQ']), ('TQQQ', ['QQQ']), ('GOOGL', ['GOOG']), ('GOOG', ['GOOGL'])]:
    x, ty = load(X); n = len(x); y = np.concatenate([load(s)[0] for s in Ys])
    g = np.diff(x, prepend=x[0]); gb, raw = bins(g.astype(np.uint64)); own = adaptive(gb, np.r_[0, gb[:-1]] * 16 + ty) + float(raw.sum())
    cf, cr, pk = walk(x, ty, y); ys = y + rng.integers(1_000_000, 10_000_000, len(y)); sf, sr, _ = walk(x, ty, ys)
    s_ = (f'| {X} given {"+".join(Ys)} | {n} | {own/n:.2f} | {cf/n:.2f} + {cr/n:.2f} = {(cf+cr)/n:.2f} | {(sf+sr)/n:.2f} | '
          f'{(own-(cf+cr))/n:+.2f} | {((sf+sr)-(cf+cr))/n:+.2f} |')
    print(s_, flush=True); out.append(s_)
open('/home/claude/bench/proto/r92/hz.txt', 'w').write('| X given R | events | own best (prev bin, type) | interval walk: flags + offset = total | same, R shifted 1-10 ms (control) | saving vs own | saving vs control |\n|---|---|---|---|---|---|---|\n' + '\n'.join(out) + '\n')
