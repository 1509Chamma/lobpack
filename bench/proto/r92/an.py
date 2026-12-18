"""Round 92 analysis of the xs.c records: own-history vs cross-stock vs lifetime-conditioned timestamp code lengths, and low-bit entropies.
All model costs are sequential KT code lengths (r66's adaptive()), bins are r66's quarter-octave bins + raw low bits at 1 bit each."""
import sys; sys.path.insert(0, '/home/claude/bench/proto/r66'); sys.path.insert(0, '/home/claude/bench'); sys.path.insert(0, '/home/claude')
import numpy as np
from ts_models import bins, adaptive
NG = 7; GN = ["MKT", "QQQFAM", "QQQCON", "QQQALL", "GOOGP", "METALS", "SPYFAM"]
REC = np.dtype([('ts', '<u8'), ('add', '<u8'), ('type', 'u1'), ('mloc', '<u2'), ('k', '<u4', NG), ('last', '<u8', NG)])
EVLOC = {'QQQ': 6449, 'AA': 2, 'A': 1}
TYPES = b'AFECXDU'
def H(x):
    _, c = np.unique(x, return_counts=True); p = c / c.sum(); return float(-(p * np.log2(p)).sum())
def code_val(v, ctx):          # bin modelled in ctx + raw bits
    b, raw = bins(v.astype(np.uint64)); return adaptive(b, ctx.astype(np.int64)) + float(raw.sum()), b
def run(sym, groups):
    r = np.fromfile(f'/home/claude/bench/proto/r92/out/{sym}.xs', REC); n = len(r)
    ts = r['ts'].astype(np.int64); ty = np.searchsorted(np.frombuffer(TYPES, 'u1'), r['type'])  # A<C? use explicit map
    tmap = np.zeros(256, np.int64); tmap[np.frombuffer(TYPES, 'u1')] = np.arange(7); ty = tmap[r['type']]
    out = []; P = lambda s: (out.append(s), print(s, flush=True))
    if sym in EVLOC:   # correctness: same events as the per-stock extraction
        ev = np.fromfile(f'/home/claude/bench/data/itch/ev/{EVLOC[sym]}.ev', np.dtype([('ts','<u8'),('ref','<u8'),('nr','<u8'),('sh','<u4'),('px','<u4'),('type','u1'),('side','u1')]))
        ok = len(ev) == n and (ev['ts'] == r['ts']).all() and (ev['type'] == r['type']).all()
        P(f'## {sym}: {n} events; matches ev file (ts, type): {ok}')
    else: P(f'## {sym}: {n} events')
    g = np.diff(ts, prepend=ts[0]); assert (g >= 0).all()
    gb, graw = bins(g.astype(np.uint64)); R = float(graw.sum()); pb = np.r_[0, gb[:-1]]; z = np.zeros(n, np.int64)
    own = {'iid': adaptive(gb, z) + R, 'type': adaptive(gb, ty) + R, 'prevbin,type': adaptive(gb, pb * 16 + ty) + R}
    best_own = min(own.values())
    P('own history          ' + '  '.join(f'{k}: {v/n:.2f}' for k, v in own.items()) + f'   (raw bits {R/n:.2f})')
    # cross-stock: code k (number of other-R events since own previous event) then residual from last R event
    res = {}
    for gi in groups:
        k = r['k'][:, gi].astype(np.int64); last = r['last'][:, gi].astype(np.int64)
        resid = np.where(k > 0, ts - last, g); assert (resid >= 0).all()
        ck, kb = code_val(k, ty)
        kc = np.minimum(kb, 47)
        cr, rb = code_val(resid, kc * 16 + ty)
        # same, with k's context also the own previous gap bin (known to decoder)
        ck2, _ = code_val(k, (np.minimum(pb, 95) // 4) * 16 + ty)
        tot = ck + cr; tot2 = ck2 + cr; res[gi] = (k, resid)
        P(f'| {sym} given {GN[gi]:7s} | k: {ck/n:5.2f} | k (ctx prev gap): {ck2/n:5.2f} | residual: {cr/n:5.2f} | total: {min(tot,tot2)/n:5.2f} | '
          f'vs own best {best_own/n:5.2f}: {(best_own-min(tot,tot2))/n:+.2f} | P(k=0) {np.mean(k==0):.3f} | median k {np.median(k):.0f} | '
          f'median resid {np.median(resid):.0f} ns | P(resid=0|k>0) {np.mean(resid[k>0]==0):.4f} | P(resid<1us|k>0) {np.mean(resid[k>0]<1000):.3f} |')
    # low bits
    P(f'low bits (plug-in entropy, n large): own gap >= 10us: mod1000 {H(g[g>=10000]%1000):.3f}/9.966  mod100 {H(g[g>=10000]%100):.3f}/6.644  '
      f'mod10 {H(g[g>=10000]%10):.3f}/3.322 (n={np.sum(g>=10000)}); ts mod 1000 {H(ts%1000):.3f}')
    for gi in groups[:1]:
        k, resid = res[gi]; m = (k > 0) & (resid >= 10000); s = (k > 0) & (resid < 1000)
        P(f'  residual to last {GN[gi]} event >= 10us: mod1000 {H(resid[m]%1000):.3f} mod100 {H(resid[m]%100):.3f} mod10 {H(resid[m]%10):.3f} (n={m.sum()}); '
          f'resid<1us: H={H(resid[s]):.3f} bits over {len(np.unique(resid[s]))} values (n={s.sum()}, log2(1000)=9.97); '
          f'top values ' + ', '.join(f'{v}:{c/s.sum():.3f}' for v, c in sorted(zip(*np.unique(resid[s], return_counts=True)), key=lambda x: -x[1])[:6]))
    # ties and types
    line = 'tie share by type (own gap=0 | resid to MKT=0, k>0): '
    k0, r0 = res[groups[0]]
    for j, c in enumerate('AFECXDU'):
        m = ty == j
        if m.sum(): line += f'{c} n={m.sum()} {np.mean(g[m]==0):.3f}|{np.mean((r0[m]==0)&(k0[m]>0)):.3f}  '
    P(line)
    if 0 in groups:
        k, resid = res[0]; m = (k > 0) & (resid == 0)
        if m.sum():
            u, c = np.unique(r['mloc'][m], return_counts=True); o = np.argsort(-c)[:6]
            P('  market ties: share by locate of the tied event: ' + ', '.join(f'{u[i]}:{c[i]/m.sum():.3f}' for i in o))
    # lifetime conditioning (reference events with known add ts)
    ref = (ty >= 2) & (r['add'] > 0); nr = ref.sum(); add = r['add'].astype(np.int64)
    if nr > 1000:
        tsp = np.r_[ts[0], ts[:-1]]; age = np.maximum(tsp - add, 0); life = ts - add
        ab, _ = bins(age.astype(np.uint64)); ao = np.minimum(ab // 4, 47); po = np.minimum(pb // 4, 47)
        gr = g[ref]; tyr = ty[ref]
        L = {}
        L['gap | type'] = code_val(gr, tyr)[0]
        L['gap | prevbin,type'] = code_val(gr, (pb[ref] * 16 + tyr))[0]
        L['gap | type, age octave'] = code_val(gr, ao[ref] * 16 + tyr)[0]
        L['gap | type, age oct, prev oct'] = code_val(gr, (ao[ref] * 64 + po[ref]) * 16 + tyr)[0]
        L['lifetime | type'] = code_val(life[ref], tyr)[0]
        L['lifetime | type, age oct'] = code_val(life[ref], ao[ref] * 16 + tyr)[0]
        P(f'lifetime models on {nr} reference events ({nr/n:.2f} of all), bits per reference event: ' + '  '.join(f'{k}: {v/nr:.2f}' for k, v in L.items()))
        P(f'  P(order acted on was added at the previous own event) {np.mean(age[ref]==0):.3f}; median lifetime {np.median(life[ref])/1e3:.0f} us; '
          f'P(lifetime < 1 ms) {np.mean(life[ref]<1e6):.3f}')
        w = ref & (life >= 1_000_000) & (life < 10_000_000)
        if w.sum() > 1000:
            us_in_ms = (life[w] // 1000) % 1000
            P(f'  lifetimes 1-10 ms (n={w.sum()}): H(us within ms) {H(us_in_ms):.3f}/9.966, H(ns within us) {H(life[w]%1000):.3f}/9.966; '
              f'top us-within-ms: ' + ', '.join(f'{v}:{c/w.sum():.4f}' for v, c in sorted(zip(*np.unique(us_in_ms, return_counts=True)), key=lambda x: -x[1])[:5]))
        # whole-stock total with the lifetime context on reference events and the r66 best context elsewhere
        nonref = ~ref
        best_ref = min(L['gap | type, age octave'], L['gap | type, age oct, prev oct'], L['gap | prevbin,type'])
        tot = code_val(g[nonref], pb[nonref] * 16 + ty[nonref])[0] + best_ref
        P(f'  whole stock: r66 context on adds + best lifetime context on references = {tot/n:.2f} bits/event vs own best {best_own/n:.2f} ({(best_own-tot)/n:+.2f})')
    return out
if __name__ == '__main__':
    G = {'QQQ': [0, 1, 2, 3], 'AA': [0, 5], 'A': [0], 'GOOG': [0, 4, 2], 'GOOGL': [0, 4, 2], 'SPY': [0, 6], 'AAPL': [0, 2], 'TQQQ': [0, 1, 3]}
    allout = []
    for s in sys.argv[1:]: allout += run(s, G[s]) + ['']
    open('/home/claude/bench/proto/r92/an_' + '_'.join(sys.argv[1:]) + '.txt', 'w').write('\n'.join(allout) + '\n')
