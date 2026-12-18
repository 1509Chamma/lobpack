"""Round 92, part 3: microsecond lead-lag between pairs of stocks. For each event of X, d = time since the latest earlier event of Y.
Baseline: the same X times shifted by a uniform 1-10 ms (keeps the local activity level, breaks exact alignment).
KL(observed || shifted) over fine log bins is, under an intensity-modulation model, the bits per X event that the latest-Y-event timing
can carry; it bounds what a multi-stock container could save from this signal."""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r92'); import numpy as np
from an import REC
rng = np.random.default_rng(92)
def load(s): return np.fromfile(f'/home/claude/bench/proto/r92/out/{s}.xs', REC)['ts'].astype(np.int64)
edges = np.r_[0, 1, np.unique(np.round(np.logspace(np.log10(100), np.log10(1e10), 161)).astype(np.int64))]
def d_since(x, y):
    j = np.searchsorted(y, x, side='left') - 1; ok = j >= 0; return x[ok] - y[j[ok]]
out = []
for X, Y in [('GOOG', 'GOOGL'), ('GOOGL', 'GOOG'), ('QQQ', 'TQQQ'), ('TQQQ', 'QQQ'), ('QQQ', 'SPY'), ('SPY', 'QQQ'), ('QQQ', 'AAPL'), ('AAPL', 'QQQ'), ('AA', 'A')]:
    x, y = load(X), load(Y)
    do = d_since(x, y); xs = np.sort(x + rng.integers(1_000_000, 10_000_000, len(x))); ds = d_since(xs[xs < x.max()], y)
    ho = np.histogram(do, edges)[0] + 0.5; hs = np.histogram(ds, edges)[0] + 0.5; po = ho / ho.sum(); ps = hs / hs.sum()
    kl = float((po * np.log2(po / ps)).sum())
    f = lambda d, t: np.mean(d < t)
    s = (f'| {X} after {Y} | {len(x)} | {f(do,1000):.4f} / {f(ds,1000):.4f} | {f(do,10000):.4f} / {f(ds,10000):.4f} | {f(do,100000):.3f} / {f(ds,100000):.3f} | '
         f'{np.mean(do==0):.5f} | {kl:.3f} |')
    print(s, flush=True); out.append(s)
open('/home/claude/bench/proto/r92/leadlag.txt', 'w').write('| X after Y | X events | P(d<1us) obs / shifted | P(d<10us) | P(d<100us) | P(d=0) | KL bits/event |\n|---|---|---|---|---|---|---|\n' + '\n'.join(out) + '\n')
