"""Round 92, part 2: cross-stock information used as *context* (cannot lose more than learning cost), plus small-gap low-digit structure.
Decoder-known features at event i of stock X, given the set R already decoded:
  q  = (first R event after X's previous event) - ts[i-1]    (time to R's next event; known without ts[i])
  kp = number of R events during X's previous gap (k[i-1])   (R's recent intensity)
All costs are sequential KT code lengths (r66 adaptive), quarter-octave bins + raw bits."""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r66'); sys.path.insert(0, '/home/claude/bench'); sys.path.insert(0, '/home/claude')
import numpy as np
from ts_models import bins, adaptive
from an import REC, GN, TYPES
def code_val(v, ctx):
    b, raw = bins(v.astype(np.uint64)); return adaptive(b, ctx.astype(np.int64)) + float(raw.sum())
def oct_(v, cap=47): b, _ = bins(np.maximum(v, 0).astype(np.uint64)); return np.minimum(b // 4, cap)
def H(x):
    u, c = np.unique(x, return_counts=True); p = c / c.sum(); return float(-(p * np.log2(p)).sum())
def HMM(x):  # Miller-Madow corrected plug-in entropy
    u, c = np.unique(x, return_counts=True); return H(x) + (len(u) - 1) / (2 * c.sum() * np.log(2))
def run(sym, groups):
    r = np.fromfile(f'/home/claude/bench/proto/r92/out/{sym}.xs', REC); n = len(r); ts = r['ts'].astype(np.int64)
    tmap = np.zeros(256, np.int64); tmap[np.frombuffer(TYPES, 'u1')] = np.arange(7); ty = tmap[r['type']]
    g = np.diff(ts, prepend=ts[0]); gb, _ = bins(g.astype(np.uint64)); pb = np.r_[0, gb[:-1]]; po = np.minimum(pb // 4, 47)
    out = []; P = lambda s: (out.append(s), print(s, flush=True))
    base_t = code_val(g, ty); base_pt = code_val(g, pb * 16 + ty); base = min(base_t, base_pt)
    P(f'## {sym} ({n} events): own (type) {base_t/n:.2f}, own (prev bin, type) {base_pt/n:.2f} bits/event')
    for gi in groups:
        nx = np.fromfile(f'/home/claude/bench/proto/r92/out/{sym}.nx{gi}', '<u8').astype(np.float64)
        assert len(nx) == n
        nxp = np.r_[ts[0], np.minimum(nx[:-1], 2**62)].astype(np.int64); q = np.maximum(nxp - np.r_[ts[0], ts[:-1]], 0); qo = oct_(q)
        k = r['k'][:, gi].astype(np.int64); kpo = np.r_[0, oct_(k)[:-1]]
        last = r['last'][:, gi].astype(np.int64); resid = np.where(k > 0, ts - last, g)
        m = {}
        m['gap|q,type'] = code_val(g, qo * 16 + ty)
        m['gap|q,prev,type'] = code_val(g, (qo * 48 + po) * 16 + ty)
        m['gap|kprev,prev,type'] = code_val(g, (kpo * 48 + po) * 16 + ty)
        m['gap|q,kprev,type'] = code_val(g, (qo * 48 + kpo) * 16 + ty)
        kb, _ = bins(k.astype(np.uint64))
        m['k|q,prev,type + resid|k,type'] = code_val(k, (qo * 48 + po) * 16 + ty) + code_val(resid, np.minimum(kb, 47) * 16 + ty)
        best = min(m, key=m.get)
        P(f'  matched deltas (own minus cross, + = cross helps): q,type vs type {(base_t-m["gap|q,type"])/n:+.2f}; q,prev,type vs prev,type {(base_pt-m["gap|q,prev,type"])/n:+.2f}; '
          f'kprev,prev,type vs prev,type {(base_pt-m["gap|kprev,prev,type"])/n:+.2f}')
        P(f'| {sym} | {GN[gi]:7s} | ' + ' | '.join(f'{v/n:.2f}' for v in m.values()) + f' | best {best}: {(base-m[best])/n:+.2f} bits/event saved | '
          f'P(gap < q) {np.mean(g < q):.3f} |')
    # small gaps: where the low digits are not uniform
    s = (g > 0) & (g < 2000); s10 = (g >= 2000) & (g < 20000)
    P(f'  own gaps 1-1999 ns: share {s.mean():.4f}; H(gap mod 10) {HMM(g[s]%10):.3f}/3.322, P(gap mod 10 == 0) {np.mean(g[s]%10==0):.3f}; '
      f'gaps 2-20 us: H(mod 10) {HMM(g[s10]%10):.3f}, P(mod10==0) {np.mean(g[s10]%10==0):.3f}; ties (gap=0) {np.mean(g==0):.4f}; min nonzero gap {g[g>0].min()} ns')
    # what the mod-10 skew is worth: code (gap // 10 bin + raw) + (gap % 10 | gap<2000 flag) vs the plain code, on the whole stock
    t1 = code_val(g // 10, pb * 16 + ty) + adaptive(g % 10, (g < 2000).astype(np.int64) * 0 + np.minimum(gb, 60), A=10)
    P(f'  decimal split (gap//10 binned | prev,type) + (gap%10 | gap bin, adaptive): {t1/n:.2f} vs {base/n:.2f} ({(base-t1)/n:+.2f})')
    return out
if __name__ == '__main__':
    G = {'QQQ': [0, 1, 2, 3], 'AA': [0, 5], 'A': [0], 'GOOG': [0, 4, 2], 'GOOGL': [0, 4, 2], 'SPY': [0, 6], 'AAPL': [0, 2], 'TQQQ': [0, 1, 3]}
    allout = []
    for s in sys.argv[1:]: allout += run(s, G[s]) + ['']
    open('/home/claude/bench/proto/r92/an2_' + '_'.join(sys.argv[1:]) + '.txt', 'w').write('\n'.join(allout) + '\n')
